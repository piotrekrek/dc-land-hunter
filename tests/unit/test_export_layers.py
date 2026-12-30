import json

import pytest
from shapely import box

from dclh_pipeline.model.features import constraint_facts
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.gdos import LAYERS as GDOS_LAYERS
from dclh_pipeline.sources.midas import LAYERS as MIDAS_LAYERS
from scripts.export_layers import SOURCES, export, pick
from scripts.shadow_score import LAYERS, measure, read_layers
from tests.unit import test_bdot10k as bdot
from tests.unit import test_gdos as gdos
from tests.unit import test_isok as isok
from tests.unit import test_midas as midas
from tests.unit.test_scoring import F, full_features

SITE = box(625000, 475000, 625500, 475300)  # 15 ha
BOWTIE = [(625400, 475000), (625500, 475100), (625500, 475000), (625400, 475100), (625400, 475000)]


def raw_store(root, zones=None):
    """One snapshot per source, written the way the connectors store them."""
    store = SnapshotStore(root)
    parts = {
        kind: gdos.feature_collection(typename, f"PL.{kind}", kind, 700_000, 500_000)
        for kind, typename in GDOS_LAYERS.items()
    }
    zones = [isok.zone(1, 625000, 475000, 100)] if zones is None else zones
    ask = {"bbox": isok.BBOX, "probabilities": [0.01, 0.002]}
    flood = {"request.json": json.dumps(ask).encode(), "page_000.gml": isok.page(zones, len(zones))}
    empty = json.dumps({"type": "FeatureCollection", "features": []}).encode()
    mining = {"request.json": json.dumps({"layers": MIDAS_LAYERS, "bbox": midas.BBOX}).encode()}
    mining |= {f"{kind}.geojson": empty for kind in MIDAS_LAYERS}
    # The forest shares half of its land with the flood zone, so the shares must not be added.
    trees = bdot.buildings_xml(
        [bdot.forest(1, 625075, 475000, "las"), bdot.forest(2, 625300, 475000, "zagajnik")]
    )
    return store, {
        "gdos": store.save("gdos", gdos.bundle(parts), suffix=".zip"),
        "isok": store.save("isok", bdot.powiat_zip(flood), suffix=".zip"),
        "midas": store.save("midas", bdot.powiat_zip(mining), suffix=".zip"),
        "bdot10k": store.save("bdot10k", bdot.powiat_zip({bdot.FOREST_MEMBER: trees}), suffix=".zip"),
    }


def dates_of(snapshots):
    return tuple((SOURCES[name], snapshots[SOURCES[name]].fetched_at.isoformat()) for name in LAYERS)


def test_export_gives_back_the_layers_the_site_was_scored_with(tmp_path):
    store, snapshots = raw_store(tmp_path / "raw")
    other = (("gdos", "2026-01-01T00:00:00+00:00"), *dates_of(snapshots)[1:])
    dates = [dates_of(snapshots)] * 2 + [other, (None, *other[1:])]
    out = tmp_path / "out"
    assert export("1421", store, dates, out) == dict(sites=4, covered=2, other_dates=1, incomplete=1)
    layers = read_layers(out / "1421-layers.json")
    facts = constraint_facts(SITE, layers)
    assert facts["flood_10_or_1_pct"].value == pytest.approx(100 / 15)
    assert facts["forest_pct"].value == pytest.approx(0.25 / 15 * 100)
    assert facts["mining_area_pct"].value == facts["protected_nature_pct"].value == 0
    net, _, issue = measure(SITE, full_features(area_ha=F(15), **facts), layers, 0.1)
    assert issue is None and net == pytest.approx(15 - 1.125)


def test_invalid_shapes_are_repaired_and_other_probabilities_left_out(tmp_path):
    zones = [isok.ring_zone(1, BOWTIE), isok.zone(2, 625000, 475000, 300, "0.002")]
    store, snapshots = raw_store(tmp_path / "raw", zones)
    export("1421", store, [dates_of(snapshots)], tmp_path / "out")
    layers = read_layers(tmp_path / "out/1421-layers.json")
    assert constraint_facts(SITE, layers)["flood_10_or_1_pct"].value == pytest.approx(0.5 / 15 * 100)


def test_missing_files_and_unknown_dates_are_reported(tmp_path):
    store, snapshots = raw_store(tmp_path / "raw")
    snapshots["isok"].path.unlink()
    with pytest.raises(FileNotFoundError, match="isok"):
        export("1421", store, [dates_of(snapshots)], tmp_path / "out")
    assert not (tmp_path / "out").exists()
    late = tuple((source, "2026-01-01T00:00:00+00:00") for source, _ in dates_of(snapshots))
    with pytest.raises(ValueError, match="manifest"):
        export("1421", store, [late], tmp_path / "out")
    with pytest.raises(ValueError, match="four layers"):
        pick([(None,) * 4])
