"""The prepared QA reports on a real database with made-up sites: they add up, name what is unknown, and hold
nothing that leads to a plot or a person."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import LineString, Point
from sqlalchemy import text

from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.model.features import Line, build_grid_index, independent_lines_fact
from dclh_pipeline.plan_refresh import reprofile_sites
from dclh_pipeline.qa import common, generate
from dclh_pipeline.qa.scoring import lines_in_polygon_circle
from dclh_pipeline.qa.top100 import _two_nodes
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.scoring.run import score_candidates, write_sites
from dclh_pipeline.scoring.types import ZoningKind
from dclh_pipeline.settings import get_settings
from tests.unit.test_scoring import F, full_features
from tests.unit.test_scoring_run import CFG, X0, Y0, layers, parcel_sites

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]
NOW = datetime.now(UTC)
TABLES = ("sites", "search_runs", "jobs", "runs", "lines", "substations", "admin_units", "aoi")


def _wipe() -> None:
    with session_scope() as session:
        for table in TABLES:
            session.execute(text(f"DELETE FROM {table}"))


def _job(
    session: Any, powiat: str, status: str, summary: dict[str, Any] | None, error: str | None = None
) -> None:
    run = session.execute(
        text(
            "INSERT INTO runs (kind, status, summary) VALUES ('search', 'ok', CAST(:s AS jsonb)) RETURNING id"
        ),
        {"s": json.dumps(summary or {})},
    ).scalar_one()
    session.execute(
        text(
            "INSERT INTO jobs (kind, status, payload, requested_by, run_id, error, finished_at) VALUES "
            "('search', :st, CAST(:p AS jsonb), 'ala@example.org', :r, :e, now())"
        ),
        {"st": status, "p": json.dumps({"powiat": powiat}), "r": run, "e": error},
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Three powiats: searched, only failed, never tried; and one east of the search area."""
    monkeypatch.setenv("DCLH_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    _wipe()
    with session_scope() as session:
        write_sites(session, score_candidates(parcel_sites(), layers(), CFG), scored_at=NOW, powiat="1421")
        box = f"ST_MakeEnvelope({X0 - 1000}, {Y0 - 1000}, {X0 + 9000}, {Y0 + 9000}, 2180)"
        session.execute(text(f"INSERT INTO aoi (geom) VALUES (ST_Multi({box}))"))
        for i, (teryt, shift) in enumerate((("1421", 0), ("1422", 2000), ("1423", 4000), ("1499", 90_000))):
            session.execute(
                text(
                    "INSERT INTO admin_units (level, teryt, name, geom) VALUES ('powiat', :t, :n, "
                    f"ST_Multi(ST_MakeEnvelope({X0 + shift}, {Y0}, {X0 + shift + 1500}, {Y0 + 1500}, 2180)))"
                ),
                {"t": teryt, "n": f"powiat próbny {i}"},
            )
        session.execute(
            text(
                "INSERT INTO lines (osm_id, voltage, confidence, source_id, as_of, geom) VALUES (10, 110000, "
                f"'estimated', 'osm_power', :at, ST_MakeLine(ST_SetSRID(ST_MakePoint({X0 + 1000}, {Y0 - 5000}), "
                f"2180), ST_SetSRID(ST_MakePoint({X0 + 1000}, {Y0 + 5000}), 2180)))"
            ),
            {"at": NOW},
        )
        session.execute(
            text(
                "INSERT INTO search_runs (teryt, last_attempt_at, last_ok_at, status, sites, error) VALUES "
                "('1421', now(), now(), 'ok', 3, NULL), ('1422', now(), NULL, 'failed', NULL, :e)"
            ),
            {"e": "ReadTimeout: https://example.org/parcel/143402_2.0001.77"},
        )
        _job(session, "1421", "done", {"sites": 3, "tiles": 40, "parcels_fetched": 900, "ru": {}})
        _job(session, "1421", "done", {"skipped": "after the night window closed"})
        _job(session, "1422", "failed", None, "ReadTimeout: https://example.org/parcel/143402_2.0001.77")
    yield tmp_path / "qa"
    _wipe()
    get_settings.cache_clear()


def _report(folder: Path, name: str) -> dict[str, Any]:
    out: dict[str, Any] = json.loads((folder / "latest" / f"{name}.json").read_text())
    return out


def test_all_reports_describe_one_snapshot_and_have_the_common_fields(world: Path) -> None:
    generate.generate_reports()
    reports = {name: _report(world, name) for name in generate.REPORTS}
    assert len({r["snapshot_id"] for r in reports.values()}) == 1
    for name, r in reports.items():
        assert r["report"] == name
        assert {
            "schema_version",
            "generated_at_utc",
            "data_as_of",
            "application_commit",
            "limitations",
        } <= set(r)
        assert r["scoring_config_version"] == common.config_version()
        assert r["population_count"] is not None and 0 <= r["coverage_pct"] <= 100


def test_nothing_in_the_reports_leads_to_a_plot_or_a_person(world: Path) -> None:
    generate.generate_reports()
    with session_scope() as session:
        ids = session.execute(text("SELECT site_id, parcel_ids FROM sites")).all()
    raw = "".join(p.read_text() for p in (world / "latest").glob("*.json"))
    for site_id, parcels in ids:
        assert site_id not in raw
        assert not any(f'"{p}"' in raw for p in parcels)
    assert "example.org" not in raw and "143402_2" not in raw
    assert not re.search(r"\b\d{6}\.\d{2,}", raw)  # EPSG:2180 coordinates


def test_scoring_histogram_and_verdicts_add_up_to_the_population(world: Path) -> None:
    generate.generate_reports()
    data = _report(world, "scoring")["data"]
    assert (data["totals"]["standard_active"], data["totals"]["standard_excluded"]) == (2, 1)
    for group in data["scores"].values():
        assert group["histogram_sums_to_population"] is True
    assert sum(v["n"] for v in data["verdicts"]["built"].values()) == 2
    assert data["top_exclusion_reasons"][0]["key"] == "flood_10_or_1_pct"
    lines = data["lines_110kv"]
    assert lines["count_vs_n1_points_mismatch"] == lines["count_vs_stored_text_mismatch"] == 0
    recount = lines["recount"]
    # The sites were measured without a grid date, so a difference could not be blamed on the code.
    assert recount["older_extract"]["equal"] == recount["sample"] == 2


def test_powiaty_tell_never_tried_failed_and_skipped_apart(world: Path) -> None:
    generate.generate_reports()
    data = _report(world, "powiaty")["data"]
    rows = {r["teryt"]: r for r in data["rows"]}
    assert set(rows) == {"1421", "1422", "1423"}  # the one east of the river is not ours
    assert {t: r["state"] for t, r in rows.items()} == {
        "1421": "ok",
        "1422": "failed_never_ok",
        "1423": "never",
    }
    searches = rows["1421"]["searches"]
    assert (searches["attempts"], searches["full"], searches["skipped"]) == (1, 1, 1)
    last = rows["1421"]["last_search"]
    assert last["parcels_fetched"] == 900
    assert last["clusters"] is None  # an older run: not measured, not zero
    assert rows["1422"]["last_failure_code"] == "source_timeout"
    assert rows["1422"]["last_search"] is None
    assert rows["1423"]["layers_pct"]["zoning"] is None  # no sites: not 0%
    assert rows["1421"]["layers_pct"]["grid_lines"] == 100.0


def test_top100_follows_the_app_order_and_is_not_padded(world: Path) -> None:
    with session_scope() as session:
        session.execute(text("UPDATE sites SET verdict_built = 'yellow', score = 50 WHERE NOT excluded"))
        expected = list(
            session.execute(
                text("SELECT site_id FROM sites WHERE NOT excluded ORDER BY score DESC, site_id")
            ).scalars()
        )
    generate.generate_reports()
    key = common.pseudonym_key(world)
    top = _report(world, "top100")["data"]["profiles"]["built"]
    assert [p["site"] for p in top["positions"]] == [common.pseudonym(key, i) for i in expected]
    assert (top["summary"]["listed"], top["summary"]["shortfall"]) == (2, 98)
    assert top["summary"]["new"] is None  # nothing to compare with yet
    assert all(set(p["level2"]) == {"kiug", "kimpzp"} for p in top["positions"])


def test_the_next_snapshot_is_compared_with_the_one_before(world: Path) -> None:
    with session_scope() as session:
        session.execute(text("UPDATE sites SET verdict_built = 'yellow' WHERE NOT excluded"))
    first = generate.generate_reports()["snapshot_id"]
    assert generate.generate_reports()["snapshot_id"] == first  # same data, same id
    assert _report(world, "scoring")["changes_since_previous"]["previous_snapshot_id"] is None
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET score = score + 1, verdict_built = 'green' WHERE site_id = "
                "(SELECT min(site_id) FROM sites WHERE NOT excluded)"
            )
        )
    assert generate.generate_reports()["snapshot_id"] != first
    changes = _report(world, "scoring")["changes_since_previous"]
    assert (changes["previous_snapshot_id"], changes["mean"]) == (first, 0.5)
    assert changes["verdicts"]["built"] == {"green": 1, "yellow": -1}
    summary = _report(world, "top100")["data"]["profiles"]["built"]["summary"]
    assert summary["new"] == summary["dropped"] == []
    assert [(c["from"], c["to"]) for c in summary["verdict_changes"]] == [("yellow", "green")]
    generate.generate_reports()  # a rerun on the same data keeps the comparison
    assert _report(world, "scoring")["changes_since_previous"]["previous_snapshot_id"] == first


def test_sources_account_for_every_configured_one(world: Path) -> None:
    generate.generate_reports()
    data = _report(world, "sources")["data"]
    ids = [s.id for s in load_sources().sources]
    assert [s["source_id"] for s in data["sources"]] == ids
    assert data["accounted_for"] == data["configured"] == len(ids) == sum(data["by_status"].values())
    by_id = {s["source_id"]: s for s in data["sources"]}
    assert by_id["prg"]["status"] == "no_data"
    assert by_id["nid"]["status"] == "not_implemented"
    assert by_id["egib"]["powiats_with_data"] == 1
    assert by_id["egib"]["published_at"] is None and by_id["egib"]["published_at_reason"]


def test_the_generator_writes_nothing_to_the_database(world: Path) -> None:
    def state() -> list[Any]:
        with session_scope() as session:
            return [
                session.execute(
                    text(f"SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {t} t")
                ).scalar()
                for t in TABLES
            ]

    before = state()
    generate.generate_reports()
    assert state() == before


def test_the_job_kind_exists() -> None:
    from dclh_pipeline.jobs import HANDLERS

    assert "qa_reports" in HANDLERS


def test_a_search_without_the_plan_register_is_not_plan_data(world: Path) -> None:
    def ru() -> dict[str, Any]:
        generate.generate_reports()
        return next(s for s in _report(world, "sources")["data"]["sources"] if s["source_id"] == "ru")

    # The search of 1421 is ok, but its summary does not say whether the register answered.
    first = ru()
    assert (first["status"], first["powiats_with_incomplete_or_unrecorded_data"]) == ("no_data", 1)
    with session_scope() as session:
        _job(session, "1421", "done", {"sites": 3, "ru_budget_exhausted": True})
    assert (ru()["status"], ru()["last_fetched_at"]) == ("no_data", None)
    with session_scope() as session:
        _job(session, "1421", "done", {"sites": 3, "ru_budget_exhausted": False})
    last = ru()
    assert (last["powiats_with_data"], last["powiats_with_incomplete_or_unrecorded_data"]) == (1, 0)
    assert last["last_fetched_at"] is not None


def test_a_failed_run_leaves_the_published_reports_readable(
    world: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generate.generate_reports()
    before = {p.name: p.read_text() for p in (world / "latest").iterdir()}
    with session_scope() as session:
        session.execute(text("UPDATE sites SET score = score + 1 WHERE NOT excluded"))

    def broken(*_: Any) -> None:
        raise RuntimeError("statement timeout")

    monkeypatch.setattr(generate, "gpz_data", broken)
    with pytest.raises(RuntimeError):
        generate.generate_reports()
    assert {p.name: p.read_text() for p in (world / "latest").iterdir()} == before


def test_a_changed_verdict_alone_is_another_snapshot(world: Path) -> None:
    first = generate.generate_reports()["snapshot_id"]
    with session_scope() as session:
        session.execute(text("UPDATE sites SET verdict_pse100 = 'yellow' WHERE NOT excluded"))
    assert generate.generate_reports()["snapshot_id"] != first


def _set_verdict(session: Any, site_id: str, profile: str, category: str, **changes: Any) -> None:
    session.execute(
        text(
            f"UPDATE sites SET verdict_{profile} = :c, "
            f"profiles = jsonb_set(profiles, '{{{profile}}}', profiles->'{profile}' || CAST(:p AS jsonb)) "
            "WHERE site_id = :s"
        ),
        {"c": category, "p": json.dumps({"category": category, **changes}), "s": site_id},
    )


def test_every_listed_verdict_says_what_keeps_it_from_green(world: Path) -> None:
    # The searched sites lack the inputs that decide, so all are "Do weryfikacji"; one gets every fact, but no plan.
    known = json.dumps(to_jsonable(full_features(zoning=F(ZoningKind.PLAN_OGOLNY_SG))))
    with session_scope() as session:
        site = session.execute(text("SELECT site_id FROM sites WHERE NOT excluded LIMIT 1")).scalar_one()
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{features}', CAST(:f AS jsonb)) "
                "WHERE site_id = :s"
            ),
            {"f": known, "s": site},
        )
    reprofile_sites()
    generate.generate_reports()
    rated = 0
    for name, profile in _report(world, "top100")["data"]["profiles"].items():
        assert profile["summary"]["verdicts_reproduced"] == profile["summary"]["listed"], name
        for r in profile["positions"]:
            p = r["profile"]
            rated += 1
            assert p["reproduced"] is True and p["score_low"] <= p["score"] <= p["score_high"]
            if r["verdict"] == "yellow":
                assert p["main_cause"] not in ("none", "unexplained")
                assert (p["score_alone_gives"] == "green") == ("score_below_green" not in p["causes"])
    assert rated


def test_each_active_site_has_one_main_cause_in_every_profile(world: Path) -> None:
    generate.generate_reports()
    data = _report(world, "scoring")["data"]
    for name, why in data["verdict_causes"].items():
        assert why["main_cause_sums_to_population"] is True
        per_category = {c: sum(keys.values()) for c, keys in why["main_cause"].items()}
        assert per_category == {c: v["n"] for c, v in data["verdicts"][name].items() if v["n"]}


def test_a_verdict_stored_under_other_rules_is_not_called_reproduced(world: Path) -> None:
    with session_scope() as session:
        site = session.execute(text("SELECT site_id FROM sites WHERE NOT excluded LIMIT 1")).scalar_one()
        _set_verdict(session, site, "built", "green", blockers=[])
    generate.generate_reports()
    why = _report(world, "scoring")["data"]["verdict_causes"]["built"]
    built = _report(world, "top100")["data"]["profiles"]["built"]
    wrong = [r for r in built["positions"] if not r["profile"]["reproduced"]]
    assert why["listed_verdicts_reproduced"]["different"] == len(wrong) == 1


def test_a_site_sampled_before_the_depth_was_stored_counts_as_level_2(world: Path) -> None:
    soil = {"value": 0.0, "source_id": "kiug", "as_of": NOW.isoformat(), "confidence": "estimated"}
    with session_scope() as session:
        site = session.execute(text("SELECT site_id FROM sites WHERE NOT excluded LIMIT 1")).scalar_one()
        session.execute(text("UPDATE sites SET detail = detail - 'depth'"))
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{features,soil_class_iii_pct}', "
                "CAST(:f AS jsonb)) WHERE site_id = :s"
            ),
            {"f": json.dumps(soil), "s": site},
        )
    generate.generate_reports()
    row = next(r for r in _report(world, "powiaty")["data"]["rows"] if r["teryt"] == "1421")
    assert '"2": 1' in json.dumps(row) and '"1": 1' in json.dumps(row)


def test_level_2_outcomes_are_disjoint_and_add_up(world: Path) -> None:
    record = {
        "kiug": {"outcome": "error", "asked_at": NOW.isoformat(), "ok_at": None},
        "kimpzp": {"outcome": "ok", "asked_at": NOW.isoformat(), "ok_at": NOW.isoformat()},
    }
    with session_scope() as session:
        site = session.execute(text("SELECT site_id FROM sites WHERE NOT excluded LIMIT 1")).scalar_one()
        session.execute(
            text("UPDATE sites SET detail = detail || CAST(:r AS jsonb) WHERE site_id = :s"),
            {"r": json.dumps({"level2": record, "depth": 2}), "s": site},
        )
    generate.generate_reports()
    level2 = _report(world, "scoring")["data"]["level2"]
    assert all(v["sums_to_population"] for v in level2.values())
    assert level2["kiug"]["outcomes"]["error"]["n"] == level2["kiug"]["outcomes"]["never_asked"]["n"] == 1
    assert level2["kiug"]["last_answer_days_ago"] is None
    assert level2["kimpzp"]["last_answer_days_ago"]["sites"] == 1
    assert (level2["kiug"]["attempted"], level2["kiug"]["to_ask_again_soon"]) == (1, 1)
    assert (level2["kimpzp"]["attempted"], level2["kimpzp"]["to_ask_again_soon"]) == (1, 0)


@pytest.mark.parametrize(
    ("first", "second", "rule"),
    [
        (5.0, 19.9, "met"),
        (5.0, 20.1, "second_station_too_far"),
        (5.0, None, "no_second_station_known"),
        (21.0, 30.0, "no_station_in_range"),
        (None, None, "stations_not_measured"),
    ],
)
def test_the_two_station_rule_says_why_it_fails(first: float | None, second: float | None, rule: str) -> None:
    assert _two_nodes(first, second, 20.0) == rule


def test_a_line_missed_by_the_old_circle_explains_the_difference() -> None:
    """A line 2998 m away, in a direction where the polygon that stood for the 3 km circle reaches 2996 m."""
    site, angle = Point(0, 0), math.pi / 64  # halfway between two corners: 16 segments a quadrant
    x, y = 2998 * math.cos(angle), 2998 * math.sin(angle)
    tangent = LineString([(x, y), (x + 5000 * math.sin(angle), y - 5000 * math.cos(angle))])
    grid = build_grid_index([], [Line(1, 110_000, tangent)], as_of=NOW, source_id="osm_power")
    cfg = load_scoring()
    fact = independent_lines_fact(site, grid, cfg)
    assert fact is not None and fact.value == 1
    assert lines_in_polygon_circle(site, grid, cfg) == 0
