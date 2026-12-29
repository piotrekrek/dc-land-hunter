import math

import geopandas as gpd
import pytest
from shapely import Point, box

from dclh_pipeline.model.features import Substation, build_grid_index
from dclh_pipeline.model.grid import SubstationClass
from scripts.audit_discovery import audit
from tests.unit.test_search import CFG, X0, Y0, grid


def pair(x=X0, y=Y0):
    return gpd.GeoDataFrame(
        geometry=[box(x - 1000, y - 1000, x, y + 1000), box(x, y - 1000, x + 1000, y + 1000)], crs=2180
    )


def lots(*geoms):
    return gpd.GeoDataFrame(
        {"parcel_id": [str(i) for i in range(len(geoms))]}, geometry=list(geoms), crs=2180
    )


@pytest.mark.parametrize(("width", "separate", "new"), [(200, 0, 1), (400, 2, 0)])
def test_two_six_ha_lots_and_two_existing_twelve_ha_sites(width, separate, new):
    p = lots(box(X0 - width, Y0, X0, Y0 + 300), box(X0, Y0, X0 + width, Y0 + 300))
    r = audit(p, pair(), grid(), CFG)
    assert r["separate"] == separate
    assert r["joint"] == r["cross_border"] == 1
    assert r["cross_without_prior_standard_overlap"] == new


def test_representative_point_on_seam_is_not_in_either_area():
    p = lots(box(X0 - 200, Y0, X0 + 200, Y0 + 300))
    r = audit(p, pair(), grid(), CFG)
    assert r["seam_points"] == r["joint"] == 1
    assert r["separate"] == r["cross_border"] == 0


def test_inside_exact_radius_but_outside_polygonal_seed():
    node = Substation(1, SubstationClass.NODE_220_400, (400000,), Point(X0, Y0))
    x = X0 + 24950 * math.cos(math.pi / 32)
    y = Y0 + 24950 * math.sin(math.pi / 32)
    p = lots(box(x, y, x + 400, y + 300), box(x + 500, y, x + 900, y + 300))
    r = audit(p, pair(x, y), build_grid_index([node], []), CFG)
    assert r["outside_seed"] == 2
    assert r["exact_grid_misses"] == 1
    assert r["joint"] == 0


def test_reject_duplicate_input_and_wrong_crs():
    p = lots(box(X0, Y0, X0 + 400, Y0 + 300))
    with pytest.raises(ValueError, match="EPSG"):
        audit(p.to_crs(4326), pair(), grid(), CFG)
    with pytest.raises(ValueError, match="unique"):
        audit(p.loc[[0, 0]], pair(), grid(), CFG)
