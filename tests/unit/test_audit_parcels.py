import geopandas as gpd
import pytest
from shapely import box

from dclh_pipeline.config import load_scoring
from scripts.audit_parcels import audit


def test_audit_small_neighbours():
    shapes = [box(300000 + i * 80, 400000, 300080 + i * 80, 400100) for i in range(15)]
    frame = gpd.GeoDataFrame({"parcel_id": range(15)}, geometry=shapes, crs=2180)
    cfg = load_scoring()
    result = audit(frame, cfg)
    assert (result["original"], result["expanded"]) == (0, 1)
    assert result["changes"][0]["area_ha"] == pytest.approx(12)
    assert result["changes"][0]["kind"] == "new"
    assert not audit(frame.iloc[:3], cfg)["changes"]
    with pytest.raises(ValueError):
        audit(frame.to_crs(4326), cfg)


def run(*shapes):
    frame = gpd.GeoDataFrame(
        {"parcel_id": [f"p{i}" for i in range(len(shapes))]}, geometry=[*shapes], crs=2180
    )
    return audit(frame, load_scoring())


def test_merge_split_and_extension_are_told_apart():
    left, right = box(300000, 400000, 300400, 400300), box(300600, 400000, 301000, 400300)
    merged = run(left, right, box(300400, 400100, 300600, 400110))
    (site,) = merged["changes"]
    assert (merged["original"], merged["expanded"], site["kind"]) == (2, 1, "merge")
    assert len(site["sources"]) == 2 and site["added"] == ["p2"]
    assert (site["parcels"], site["small_parcels"]) == (3, 1)
    assert [o["into"] for o in merged["originals"]] == [[site["site_id"]]] * 2

    (site,) = run(left, box(300400, 400000, 300430, 400300))["changes"]
    assert site["kind"] == "extension" and not site["road_like"]
    assert site["area_ha"] == pytest.approx(12.9)

    blocks = [box(300000 + i * 200, 400000, 300200 + i * 200, 400500) for i in range(6)]
    lots = [box(300000 + i * 50, 400500, 300050 + i * 50, 400600) for i in range(60)]
    cut = run(*blocks, *lots)
    assert cut["original"] == 1 and "split" in {c["kind"] for c in cut["changes"]}
    (origin,) = cut["originals"]
    assert len(origin["into"]) > 1 or origin["lost_ha"] > 0
    assert not run(left, right)["changes"] and not run(left, right)["originals"]


def test_shape_of_a_road_and_of_parts_with_gaps():
    (road,) = run(*(box(300000 + i * 300, 400000, 300300 + i * 300, 400010) for i in range(40)))["changes"]
    assert road["kind"] == "new" and road["road_like"] and road["parcels"] == 40
    parts = [box(300000 + i * 83, 400000, 300080 + i * 83, 400100) for i in range(15)]  # 3 m gaps
    (site,) = run(*parts)["changes"]
    assert site["area_ha"] == pytest.approx(12) and site["largest_part_ha"] == pytest.approx(0.8)
