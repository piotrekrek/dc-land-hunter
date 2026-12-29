"""No database, remote mirror, object payloads or real source data required."""

import json
from datetime import date

import pytest

from scripts.audit_source_health import audit

TODAY = date(2026, 12, 29)


def append(root, source, day, sha="a", good=True):
    path = root / source / "manifest.jsonl"
    path.parent.mkdir(exist_ok=True)
    record = dict(
        source_id=source,
        fetched_at=f"2026-12-{day:02d}T12:00:00Z",
        good=good,
        sha256=sha,
        url="private",
        path="private",
    )
    with path.open("a") as f:
        print(json.dumps(record), file=f)


def test_failed_parse_on_required_source(tmp_path):
    append(tmp_path, "prg", 10)
    append(tmp_path, "prg", 29, "b", False)
    report = audit(tmp_path, TODAY)
    assert report["prg"]["flags"] == ["unvalidated_latest"]
    assert report["prg"]["age_days"] == 19
    assert report["prg"]["read_policy"] == "latest"
    assert report["gdos"]["flags"] == ["missing_manifest"]
    assert "private" not in json.dumps(report)


def test_refresh_of_same_bytes_and_reversion(tmp_path):
    for day, sha in [(1, "a"), (9, "b"), (12, "a"), (22, "a")]:
        append(tmp_path, "tauron", day, sha)
    row = audit(tmp_path, TODAY)["tauron"]
    assert row["age_days"] == 7
    assert row["same_good_bytes_since"] == "2026-12-12"
    assert row["flags"] == []
    assert audit(tmp_path, date(2026, 12, 30))["tauron"]["flags"] == ["over_declared_interval"]


@pytest.mark.parametrize(("day", "expected"), [(30, "future_fetch"), (1, "out_of_order")])
def test_bad_dates(tmp_path, day, expected):
    append(tmp_path, "osm_power", 5)
    append(tmp_path, "osm_power", day)
    assert audit(tmp_path, TODAY)["osm_power"]["flags"] == [expected]


def test_malformed_manifest_does_not_hide_other_sources(tmp_path):
    append(tmp_path, "gdos", 12, "a", False)
    append(tmp_path, "prg", 8)
    (tmp_path / "prg" / "manifest.jsonl").write_text("{")
    report = audit(tmp_path, TODAY)
    assert report["prg"]["flags"] == ["invalid_manifest"]
    assert report["gdos"]["flags"] == ["unvalidated_latest", "no_validated_fetch"]
