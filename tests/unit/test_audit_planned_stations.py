import pytest

from scripts.audit_planned_stations import audit

TEXT = """(STAN NA 30 LISTOPADA 2026 ROKU)
5. Zestawienie dostępnych mocy przyłączeniowych odbiorczych
1. AAA – A 200
2. BBB – B 500
3. CCC – C 100
4. DDD – truncated
Oprócz wyżej wymienionych stacji
1. EEE – E 500
"""


def test_distinguishes_parser_gaps_missing_positions_and_shared_points(tmp_path):
    coords = tmp_path / "coords.csv"
    coords.write_text("symbol,lat,lon\nAAA,51,17\nBBB,51.0,17\nEEE,52,16\n")
    result = audit(TEXT, ["AAA", "BBB", "CCC", "DDD"], ["EEE"], coords)
    assert result["as_of"] == "2026-11-30"
    assert result["not_parsed"] == ["DDD"]
    assert result["no_coordinate_row"] == ["CCC", "DDD"]
    assert result["mapped_dedicated_count"] == 2
    assert result["distinct_points"] == 1
    assert result["shared_points"] == [["AAA", "BBB"]]
    assert result["other_review_only"] == ["EEE"]
    assert result["unexpected_in_parser"] == []


def test_table_leak_is_visible(tmp_path):
    coords = tmp_path / "coords.csv"
    coords.write_text("symbol,lat,lon\nEEE,52,16\n")
    result = audit(TEXT.replace("Oprócz", "Inne"), ["AAA", "BBB", "CCC", "DDD"], ["EEE"], coords)
    assert result["unexpected_in_parser"] == ["EEE"]
    assert result["mapped_dedicated_count"] == 0


@pytest.mark.parametrize("line", ["AAA,17,51", "AAA,51,17\nAAA,52,17"])
def test_bad_locations_stop_audit(tmp_path, line):
    coords = tmp_path / "coords.csv"
    coords.write_text(f"symbol,lat,lon\n{line}\n")
    with pytest.raises(ValueError, match="coordinates"):
        audit(TEXT, ["AAA", "BBB", "CCC", "DDD"], ["EEE"], coords)
