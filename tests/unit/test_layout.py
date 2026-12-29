from datetime import UTC, datetime

import pytest
from shapely import Polygon, box
from shapely.affinity import rotate, translate

from dclh_pipeline.model.layout import preview
from tests.unit.test_rtb import CFG, clean_detail, streams

NOW = datetime(2026, 12, 29, tzinfo=UTC)


def study(*geoms):
    return preview({str(i): translate(g, 636979, 486965) for i, g in enumerate(geoms)}, CFG, NOW)


def test_losing_bridge_splits_the_site():
    r = study(box(0, 0, 180, 200), box(180, 0, 200, 200), box(200, 0, 380, 200))
    assert r.minimum_ha == 5 and r.footprint
    assert r.losses[1].remaining_ha == 3.6
    assert r.losses[1].effect == "below_minimum"
    assert r.source_id == "uldk" and r.as_of == NOW and r.confidence == "estimated"


def test_fit_only_in_qualifying_component():
    r = study(box(0, 0, 1000, 60), box(2000, 0, 2220, 140))
    assert r.largest_ha == 6 and r.footprint is None
    r = study(box(0, 0, 1000, 60), box(0, 60, 220, 200))
    assert r.footprint and r.losses[1].effect == "no_fit_found"


def test_boundary_threshold_overlap_and_hole():
    r = study(box(0, 0, 250, 200), box(250, 0, 500, 200))
    assert all(loss.effect == "retained" for loss in r.losses)
    assert study(box(0, 0, 250, 200), box(240, 0, 500, 200)) is None
    ring = box(0, 0, 400, 400).difference(box(60, 60, 340, 340))
    assert study(ring).footprint is None
    assert study(box(0, 0, 200, 200), box(201, 0, 401, 200)).losses == []
    assert preview({"a": box(0, 0, 250, 200)}, CFG, NOW).minimum_ha == 10


def test_rotated_footprint_is_inside():
    shape = rotate(box(0, 0, 390, 135), 30)
    r = study(shape)
    rect = Polygon([(x, -y) for x, y in r.footprint])
    assert translate(shape, 636979, 486965).covers(rect)
    assert rect.area == pytest.approx(24000)


@pytest.mark.parametrize(
    ("count", "status"), [(10, "green"), (11, "yellow"), (30, "yellow"), (31, "red"), (None, "yellow")]
)
def test_no_owner_inference(count, status):
    detail = clean_detail()
    detail["features"]["parcel_count"]["value"] = count
    land = streams(detail)["land"]
    assert land.status == status
    message = " ".join(r.text_pl for r in land.reasons)
    assert "wielu właścicieli" not in message
    assert ("Liczba właścicieli nieustalona" in message) == bool(count and count > 10)


def test_resolve_only_previews_complete_sets(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from dclh_api.routers import checks
    from dclh_pipeline.parcel_check import Resolution

    fetched = datetime(2026, 12, 1, tzinfo=UTC)
    parcel = SimpleNamespace(geom=box(0, 0, 600, 300), parcel_id="sample", fetched_at=NOW)
    older = SimpleNamespace(geom=box(600, 0, 700, 300), parcel_id="older", fetched_at=fetched)
    result = Resolution(items=[parcel, older], issues=[])
    monkeypatch.setattr(checks, "get_settings", lambda: SimpleNamespace(contact_email="test@example.org"))
    monkeypatch.setattr(checks, "build_client", lambda settings: (nullcontext(), None))
    monkeypatch.setattr(checks, "load_aoi", lambda session: None)
    monkeypatch.setattr(checks, "resolve_parcels", lambda *args: result)
    monkeypatch.setattr(
        checks, "_outline", lambda item: checks.ResolvedParcelOut.model_construct(parcel_id=item.parcel_id)
    )
    body = checks.ResolveIn(text="sample")
    layout = checks.resolve(body, None).layout
    assert layout.footprint
    assert layout.as_of == fetched  # the oldest cached outline, not today
    result = Resolution(items=[parcel], issues=[], dropped=1)
    assert checks.resolve(body, None).layout is None
