from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from shapely.geometry import box

from dclh_pipeline.backfill_buildings import buildings_patch, powiat_snapshots
from dclh_pipeline.model.features import GeomIndex, Layer
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.snapshots import SnapshotStore

BASE = "https://opendata.geoportal.gov.pl/bdot10k/schemat2021"
LAYER = Layer(
    "bdot10k", GeomIndex([box(0, 0, 100, 100)]), datetime(2026, 12, 1, tzinfo=UTC), Confidence.VERIFIED
)


def test_the_latest_good_zip_of_each_powiat_is_used(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path)

    def save(content: bytes, url: str, day: int, *, good: bool = True) -> None:
        snap = store.save(
            "bdot10k", content, suffix=".zip", url=url, fetched_at=datetime(2026, 11, day, tzinfo=UTC)
        )
        if good:
            store.mark_good(snap)

    save(b"old", f"{BASE}/02/0223_GML.zip", 1)
    save(b"new", f"{BASE}/02/0223_GML.zip", 2)
    save(b"broken", f"{BASE}/02/0223_GML.zip", 3, good=False)  # never parsed: not used
    save(b"other", f"{BASE}/14/1421_GML.zip", 1)
    found = powiat_snapshots(store)
    assert set(found) == {"0223", "1421"}
    assert found["0223"].path.read_bytes() == b"new"


def test_the_patch_carries_both_facts_and_a_rerun_writes_nothing() -> None:
    site = box(0, 0, 500, 500)  # 25 ha, a 1 ha hall in the corner
    first = buildings_patch({"area_ha": {"value": 25.0}}, site, LAYER)
    assert set(first) == {"built_up_pct", "built_free_ha"}
    assert first["built_up_pct"]["value"] == 4.0
    assert first["built_up_pct"]["source_id"] == "bdot10k"
    stored = {"area_ha": {"value": 25.0}} | first
    assert buildings_patch(stored, site, LAYER) == {}
