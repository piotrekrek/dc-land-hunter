"""Synthetic source audit, compact clusters and date gates."""

from zipfile import ZipFile

import geopandas as gpd
import pytest
from shapely import LineString, Point, box

from dclh_pipeline.config import load_scoring
from scripts.site_pilot import HISTORICAL_INPUTS, REGISTER, compare, coverage, heritage, history


def frame(x=636979):
    return gpd.GeoDataFrame(
        {"parcel_id": list("abcd")},
        geometry=[
            box(x, 486965, x + 200, 487165),
            *[box(x + 1000 + i * 50, 486965, x + 1050 + i * 50, 487205) for i in range(3)],
        ],
        crs=2180,
    )


def test_separate_compact_and_precluster_effects():
    cfg = load_scoring()
    f = frame()
    out = compare(f, cfg)
    assert out["baseline"]["sites"] == 0 and out["compact"]["sites"] == 2
    assert out["standalone"]["compact_lots"] == 1
    assert out == compare(f.iloc[::-1], cfg)
    assert compare(frame(320000), cfg)["compact"]["sites"] == 0
    f.geometry = [box(636979 + i * 40, 486965, 637019 + i * 40, 487165) for i in range(4)]
    out = compare(f, cfg)
    assert out["compact"]["sites"] == out["all_lots"]["sites"] == 0
    assert out["combined"]["sites"] == 1
    with pytest.raises(ValueError):
        compare(f.to_crs(4326), cfg)


def test_register_archive_deduplicates_objects_and_fails_on_incomplete_input(tmp_path):
    unit = "0000001"
    for reg, stem in REGISTER.items():
        with ZipFile(tmp_path / f"{reg}-{unit}.zip", "w") as archive:
            for kind, g in {
                "area": box(500000, 500000, 500030, 500030),
                "point": Point(500001, 500001),
                "line": LineString([(500001, 500001), (500010, 500010)]),
            }.items():
                name = f"rej_{stem}_{kind}_{unit}"
                gpd.GeoDataFrame({"INSPIRE_ID": ["same"]}, geometry=[g], crs=2180).to_file(
                    tmp_path / (name + ".shp")
                )
                for part in tmp_path.glob(name + ".*"):
                    archive.write(part, unit + "/" + part.name)
    results = heritage(
        tmp_path, unit, [box(500000, 500000, 500005, 500005), box(510000, 510000, 510001, 510001)]
    )
    for data in results.values():
        assert data["geometries"] == 3
        assert data["sites_to_review"] == data["hit_objects"] == data["objects"] == 1
    with ZipFile(tmp_path / f"ZRN-{unit}.zip", "w"):
        pass
    with pytest.raises(ValueError, match="Incomplete"):
        heritage(tmp_path, unit, [])


def test_coverage_never_counts_unknown_as_current():
    row = dict(
        color="green",
        critical=[],
        unknown=["headroom"],
        facts={
            "zoning": ["ru", None, "estimated"],
            "dist_telecom_node_km": ["uke", "2021-12-31", "estimated"],
            "dist_public_road_m": ["test", "2028-01-01", "verified"],
        },
    )
    snap = dict(powiat="0000", profile="built", standard=[row], small=[], as_of="2026-12-29")
    out = coverage(snap)["coverage"]["standard"]
    assert out["green_unknown"] == 1 and out["green_critical"] == 0
    assert out["facts"]["zoning"] == {"undated": 1}
    assert out["facts"]["published_gpz_headroom_mw"] == {"missing": 1}
    assert out["facts"]["dist_telecom_node_km"] == {"over365": 1}
    assert out["facts"]["dist_public_road_m"] == {"future": 1}


def test_replay_rejects_late_evidence_and_known_projects():
    record = dict(source_id="test", published="2021-12-10", effective="2021-12-01")
    case = dict(
        cutoff="2021-12-29",
        first_commitment="2022-01-10",
        footprint_verified=True,
        inputs={k: record.copy() for k in HISTORICAL_INPUTS},
    )
    assert history(case)["ready_for_review"]
    case["inputs"]["fibre"]["published"] = "2021-12-31"
    case["inputs"].pop("grid")
    case["first_commitment"] = "2021-12-29"
    assert set(history(case)["reasons"]) == {"late:fibre", "missing:grid", "already_known"}


def test_boundary_expansion_detects_false_compact_sites():
    f = frame()
    full = gpd.GeoDataFrame(
        {"parcel_id": list("abcde")}, geometry=[*f.geometry, box(637179, 486965, 637379, 487165)], crs=2180
    )
    cfg = load_scoring()
    assert compare(f, cfg, expanded=full)["boundary_check"] == dict(original=2, same_parcel_set=1)
    with pytest.raises(ValueError, match="Expanded"):
        compare(f, cfg, expanded=f.iloc[:2])
