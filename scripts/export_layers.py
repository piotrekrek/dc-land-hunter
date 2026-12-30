"""Export the constraint layers a powiat was scored with, for `scripts.shadow_score --layers`.

Offline: reads the scratch database and raw snapshots already on disk, and never downloads anything.
"""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import pyogrio
from shapely import make_valid
from sqlalchemy import text

from dclh_pipeline.config import load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.bdot10k import Bdot10kConnector
from dclh_pipeline.sources.gdos import GdosConnector, protected_areas
from dclh_pipeline.sources.isok import PROBABILITY_1PCT, IsokConnector, zones_with_probability
from dclh_pipeline.sources.midas import MidasConnector
from scripts.shadow_score import LAYERS

SOURCES = dict(protected_nature="gdos", flood_10_or_1="isok", forest="bdot10k", mining_area="midas")
NO_BBOX = (0.0, 0.0, 0.0, 0.0)  # only a download uses it; parse reads the bbox saved in the snapshot


def stored_dates(powiat):
    """One entry per site: the (source, date) of its four layers, None for a layer it has no fact for."""
    query = text("SELECT detail->'features' AS features FROM sites WHERE powiat=:powiat")
    with session_scope() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        rows = session.execute(query, dict(powiat=powiat)).scalars().all()
    out = []
    for features in rows:
        facts = [(features or {}).get(name + "_pct") for name in LAYERS]
        out.append(tuple((f["source_id"], f["as_of"]) if f else None for f in facts))
    return out


def pick(dates):
    """The set of layer dates most sites share. One export holds one date per layer."""
    complete = Counter(d for d in dates if all(x and x[1] for x in d))
    if not complete:
        raise ValueError("No site has all four layers with a date")
    best, count = max(complete.items(), key=lambda kv: (kv[1], kv[0]))
    chosen = dict(zip(LAYERS, best, strict=True))
    for name, (source, _) in chosen.items():
        if source != SOURCES[name]:
            raise ValueError(f"{name}: unexpected source {source}")
    return chosen, count


def find(store, chosen):
    """The snapshot each layer came from. The object may be missing on this disk."""
    out = {}
    for name, (source, as_of) in chosen.items():
        stamp = datetime.fromisoformat(as_of)
        hits = [s for s in store.history(source) if s.fetched_at == stamp]
        if not hits:
            raise ValueError(f"{name}: no {source} snapshot of {as_of} in the manifest")
        out[name] = hits[-1]
    return out


def geometries(name, snapshot, powiat):
    """The same polygons the search used. Invalid ones are repaired, since the reader refuses them."""
    spec = load_sources().get(SOURCES[name])
    if name == "protected_nature":
        shapes = protected_areas(GdosConnector(spec).parse(snapshot)).geometry
    elif name == "flood_10_or_1":
        table = IsokConnector(spec, bbox=NO_BBOX).parse(snapshot)
        shapes = zones_with_probability(table, PROBABILITY_1PCT)
    elif name == "mining_area":
        table = MidasConnector(spec, bbox=NO_BBOX).parse(snapshot)
        shapes = table[table["kind"] == name].geometry
    else:
        shapes = Bdot10kConnector(spec, teryt=powiat).parse_forest(snapshot).geometry
    return [g if g.is_valid else make_valid(g) for g in shapes]


def export(powiat, store, dates, out):
    chosen, count = pick(dates)
    snapshots = find(store, chosen)
    missing = sorted({str(s.path) for s in snapshots.values() if not s.path.exists()})
    if missing:
        raise FileNotFoundError("Copy these raw files first:\n" + "\n".join(missing))
    out.mkdir(parents=True, exist_ok=True)
    meta = {}
    for name, snapshot in snapshots.items():
        frame = gpd.GeoDataFrame(geometry=geometries(name, snapshot, powiat), crs=2180)
        file = f"{powiat}-{name}.gpkg"
        frame.to_file(out / file, layer=name, driver="GPKG", engine="pyogrio", geometry_type="Unknown")
        meta[name] = dict(file=file, source_id=chosen[name][0], as_of=chosen[name][1], features=len(frame))
    (out / f"{powiat}-layers.json").write_text(json.dumps(meta, indent=2))
    incomplete = sum(not all(x and x[1] for x in d) for d in dates)
    return dict(
        sites=len(dates), covered=count, other_dates=len(dates) - count - incomplete, incomplete=incomplete
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("powiat")
    parser.add_argument("raw", type=Path, help="copy of data/raw (manifests and the files they name)")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    # Otherwise GDAL asks the ISOK server for the GML schema while it parses a local file.
    pyogrio.set_gdal_config_options({"GML_DOWNLOAD_SCHEMA": "NO"})
    try:
        result = export(args.powiat, SnapshotStore(args.raw), stored_dates(args.powiat), args.out)
    except (ValueError, FileNotFoundError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))
