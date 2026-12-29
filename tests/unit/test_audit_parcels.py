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
