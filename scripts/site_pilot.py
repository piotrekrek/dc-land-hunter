"""Read-only experiments on local NID archives, seed parcels and frozen shadow exports."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zipfile import ZipFile

import geopandas as gpd
from shapely import STRtree, union_all

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.sites import Parcel, cluster_sites
from dclh_pipeline.scoring.zones import area_zone, lowest_ha_min, zoned_config

REGISTER = {"ZRN": "nieruchome", "ZRA": "archeo"}
SHAPES = {"area": "Polygon", "line": "LineString", "point": "Point"}
FIELDS = (
    "dist_gpz110_operator_km",
    "published_gpz_headroom_mw",
    "published_gpz_osm_id",
    "zoning",
    "dist_telecom_node_km",
    "dist_public_road_m",
    "built_up_pct",
    "on_heritage_register",
    "soil_class_i_ii_pct",
    "soil_class_iii_pct",
    "protected_nature_pct",
    "forest_pct",
    "flood_10_or_1_pct",
    "mining_area_pct",
)


def read_register(folder, unit, register):
    """Read only geometry and an object identifier. Keep zero counts and file failures distinct."""
    if not re.fullmatch("[0-9]{7}", unit):
        raise ValueError("Expected a seven-digit municipality code")
    path = folder / f"{register}-{unit}.zip"
    entries = []
    with ZipFile(path) as archive:
        names = archive.namelist()
        for kind, geometry in SHAPES.items():
            stem = f"{unit}/rej_{REGISTER[register]}_{kind}_{unit}"
            if any(names.count(stem + suffix) != 1 for suffix in (".shp", ".prj", ".shx", ".dbf")):
                raise ValueError(f"Incomplete or ambiguous NID archive: {stem}")
            df = gpd.read_file(f"/vsizip/{path.resolve()}/{stem}.shp", columns=["INSPIRE_ID"]).to_crs(2180)
            if (
                df.INSPIRE_ID.isna().any()
                or not df.geometry.is_valid.all()
                or df.geometry.is_empty.any()
                or not df.geom_type.isin([geometry, "Multi" + geometry]).all()
            ):
                raise ValueError(f"Unusable NID layer: {stem}")
            entries.extend((kind, str(i), g) for i, g in zip(df.INSPIRE_ID, df.geometry, strict=True))
    return entries


def heritage(folder, unit, geoms):
    """Report a review signal only. Never infer absence of legal protection from a spatial miss."""
    result = {}
    for reg in REGISTER:
        entries = read_register(folder, unit, reg)
        tree = STRtree([g for _, _, g in entries])
        hits = [tree.query(g, predicate="intersects") for g in geoms]
        result[reg] = dict(
            geometries=len(entries),
            objects=len({i for _, i, _ in entries}),
            by_kind=dict(Counter(k for k, _, _ in entries)),
            sites_to_review=sum(len(h) > 0 for h in hits),
            hit_objects=len({entries[i][1] for h in hits for i in h}),
        )
    return result


def scenarios(frame, cfg):
    """Use the same bounded input in every arm. Never alter production parameters."""
    ids = frame["parcel_id"]
    shapes = frame.geometry
    if (
        frame.crs is None
        or frame.crs.to_epsg() != 2180
        or not 0 < len(frame) <= 10000
        or ids.isna().any()
        or ids.astype(str).duplicated().any()
        or not shapes.is_valid.all()
        or (shapes.area <= 0).any()
        or not shapes.geom_type.isin(["Polygon", "MultiPolygon"]).all()
    ):
        raise ValueError("Expected 1–10000 unique polygon parcels in EPSG:2180")
    parcels = sorted(
        [Parcel(str(i), None, g) for i, g in zip(ids, shapes, strict=True)], key=lambda p: p.parcel_id
    )
    floor = lowest_ha_min(cfg, union_all(list(shapes)).envelope)

    def group(limit):
        return cluster_sites(
            [p for p in parcels if p.geom.area / 10000 >= limit],
            mw_per_ha=cfg.target.mw_per_ha,
            split_suggestion_ha=cfg.target.large_site_split_ha,
            max_site_ha=cfg.target.large_site_split_ha,
            min_piece_ha=floor,
        )

    def qualify(groups, compact):
        selected = []
        for site in groups:
            zone = area_zone(cfg, site.geom)
            minimum = zoned_config(cfg, zone).target.ha_min
            if compact and zone is not None and zone.name == "Warszawa":
                minimum = min(minimum, 3.0)
            if site.area_ha >= minimum:
                selected.append(site)
        return selected

    current = group(cfg.search.min_parcel_ha)
    expanded = group(0)
    return dict(
        baseline=qualify(current, False),
        compact=qualify(current, True),
        all_lots=qualify(expanded, False),
        combined=qualify(expanded, True),
    )


def compare(frame, cfg, folder=None, unit=None, expanded=None):
    arms = scenarios(frame, cfg)
    baseline = {p for s in arms["baseline"] for p in s.parcel_ids}
    out = {}
    for arm, sites in arms.items():
        covered = {p for s in sites for p in s.parcel_ids}
        out[arm] = dict(
            sites=len(sites),
            added_parcels=len(covered - baseline),
            lost_parcels=len(baseline - covered),
            disconnected=sum(s.geom.geom_type == "MultiPolygon" for s in sites),
            below_five=sum(s.area_ha < 5 for s in sites),
        )
    # Test the effect of clustering itself. Do not count parts of a larger site as new land.
    singles = {
        str(i)
        for i, g in zip(frame["parcel_id"], frame.geometry, strict=True)
        if 30000 <= g.area < 50000 and (zone := area_zone(cfg, g)) is not None and zone.name == "Warszawa"
    }
    out["standalone"] = dict(compact_lots=len(singles), already_in_baseline=len(singles & baseline))
    if expanded is not None:
        # A clipped extract can turn part of a larger cluster into an apparent compact site.
        larger = scenarios(expanded, cfg)
        by_id = dict(zip(expanded["parcel_id"].astype(str), expanded.geometry, strict=True))
        if any(
            str(i) not in by_id or not geom.equals(by_id[str(i)])
            for i, geom in zip(frame["parcel_id"], frame.geometry, strict=True)
        ):
            raise ValueError("Expanded input must contain the same parcels and geometry")
        before = {s.parcel_ids for s in arms["compact"] if s.area_ha < 5}
        after = {s.parcel_ids for s in larger["compact"] if s.area_ha < 5}
        out["boundary_check"] = dict(original=len(before), same_parcel_set=len(before & after))
    if folder is not None:
        # Keep the municipal filter independent from any candidate score.
        if set(frame["gmina"].astype(str)) != {unit}:
            raise ValueError("Use a single matching gmina for the NID comparison")
        out["nid_parcels"] = heritage(folder, unit, list(frame.geometry))
        out["nid_combined"] = heritage(folder, unit, [s.geom for s in arms["combined"]])
    return out


def coverage(snapshot):
    cutoff = date.fromisoformat(snapshot["as_of"])
    report = {}
    for kind in ("standard", "small"):
        rows = snapshot[kind]
        counts = {}
        for key in FIELDS:
            buckets = Counter()
            for row in rows:
                fact = row["facts"].get(key)
                if not fact or fact[2] == "missing":
                    buckets["missing"] += 1
                elif not fact[1]:
                    buckets["undated"] += 1
                else:
                    days = (cutoff - datetime.fromisoformat(fact[1]).date()).days
                    buckets["future" if days < 0 else "over365" if days > 365 else "0to365"] += 1
            counts[key] = dict(buckets)
        green = [r for r in rows if r["color"] == "green"]
        report[kind] = dict(
            rows=len(rows),
            green=len(green),
            green_critical=sum(bool(r["critical"]) for r in green),
            green_unknown=None
            if any("unknown" not in r for r in green)
            else sum(bool(r["unknown"]) for r in green),
            facts=counts,
        )
    return dict(powiat=snapshot["powiat"], profile=snapshot["profile"], as_of=str(cutoff), coverage=report)


HISTORICAL_INPUTS = ("aoi", "parcels", "grid", "zoning", "buildings", "constraints", "roads", "fibre")


def history(case):
    """Gate historical claims on both the effective and public release dates."""
    cutoff = date.fromisoformat(case["cutoff"])
    reasons = []
    if not case.get("first_commitment"):
        reasons.append("unknown_commitment")
    elif date.fromisoformat(case["first_commitment"]) <= cutoff:
        reasons.append("already_known")
    if case.get("footprint_verified") is not True:
        reasons.append("unverified_footprint")
    inputs = case["inputs"]
    for key in sorted(set(HISTORICAL_INPUTS) | set(inputs)):
        entry = inputs.get(key) or {}
        if not all(entry.get(k) for k in ("source_id", "effective", "published")):
            reasons.append(f"missing:{key}")
        elif any(date.fromisoformat(entry[k]) > cutoff for k in ("effective", "published")):
            reasons.append(f"late:{key}")
    return dict(cutoff=str(cutoff), ready_for_review=not reasons, reasons=reasons)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    replay = commands.add_parser("history")
    replay.add_argument("manifest", type=Path)
    cov = commands.add_parser("coverage")
    cov.add_argument("files", type=Path, nargs="+")
    study = commands.add_parser("compare")
    study.add_argument("seed", type=Path)
    study.add_argument("--nid", type=Path)
    study.add_argument("--gmina")
    study.add_argument("--expanded", type=Path)
    args = parser.parse_args()
    if args.command == "history":
        result = [history(case) for case in json.loads(args.manifest.read_text())]
    elif args.command == "coverage":
        result = [coverage(json.loads(p.read_text())) for p in args.files]
    else:
        if bool(args.nid) != bool(args.gmina):
            parser.error("Pass --nid and --gmina together")
        expanded = gpd.read_file(args.expanded, rows=10001) if args.expanded else None
        result = compare(gpd.read_file(args.seed, rows=10001), load_scoring(), args.nid, args.gmina, expanded)
    print(json.dumps(result, indent=2))
