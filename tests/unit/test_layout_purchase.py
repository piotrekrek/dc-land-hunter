"""Minimum purchase geometry for a fixed preview. No ownership or availability assumptions."""

from datetime import UTC, datetime

import pytest
from shapely import MultiPolygon, Polygon, box, union_all

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.layout import _purchase, preview

NOW = datetime(2026, 12, 30, tzinfo=UTC)
CFG = load_scoring()
RECT = box(10, 10, 210, 130)


def pick(parcels, minimum=5):
    return _purchase(parcels, union_all(list(parcels.values())), RECT, minimum)


def test_preview_preserves_shown_rectangle_and_date():
    parcels = {"site": box(0, 0, 500, 200), "extra": box(700, 0, 800, 100)}
    r = preview(parcels, CFG, NOW)
    assert r.as_of == NOW and r.source_id == "uldk"
    assert r.purchase.method == "exhaustive"
    assert r.purchase.parcel_ids == ["site"]
    assert r.purchase.area_ha == r.purchase.contiguous_ha == 10
    assert r.purchase.omitted_ha == 1
    assert parcels["site"].covers(Polygon([(x, -y) for x, y in r.footprint]))


def test_no_purchase_when_shape_or_area_fails():
    assert preview({"thin": box(0, 0, 2000, 55)}, CFG, NOW).purchase is None
    assert preview({"small": box(0, 0, 250, 200)}, CFG, NOW).purchase is None


def test_two_individually_optional_lots_cannot_both_be_dropped():
    parcels = {
        "core": box(0, 0, 220, 200),
        "small": box(220, 0, 250, 200),
        "large": box(-80, 0, 0, 200),
    }
    selected = pick(parcels)
    assert selected.parcel_ids == ["core", "small"]
    assert selected.area_ha == 5
    assert selected.omitted_ha == pytest.approx(1.6)
    assert pick(dict(reversed(parcels.items()))) == selected
    parcels["large"] = box(-30, 0, 0, 200)
    assert pick(parcels).parcel_ids == ["core", "large"]


def test_bridge_is_required_and_detached_land_counts_only_as_gross():
    parcels = {
        "a": box(0, 0, 220, 200),
        "b": box(220, 0, 230, 200),
        "c": MultiPolygon([box(230, 0, 260, 200), box(900, 0, 2000, 200)]),
    }
    assert pick({"a": parcels["a"], "c": parcels["c"]}) is None
    result = pick(parcels)
    assert result.parcel_ids == ["a", "b", "c"]
    assert result.contiguous_ha == 5.2
    assert result.area_ha == 27.2 and result.omitted_ha == 0


@pytest.mark.parametrize(("count", "method"), [(7, "exhaustive"), (8, "greedy"), (20, "greedy")])
def test_bounded_search_is_repeatable_and_preserves_a_witness(count, method):
    parcels = {str(i): box(i * 50, 0, (i + 1) * 50, 200) for i in range(count)}
    result = pick(parcels)
    assert result == pick(dict(reversed(parcels.items())))
    assert result.method == method
    assert result.parcel_ids == ["0", "1", "2", "3", "4"]
    assert result.area_ha == result.contiguous_ha == 5
