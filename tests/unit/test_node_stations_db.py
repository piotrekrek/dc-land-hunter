"""The PSE 100+ station view (PLAN.md E1-E5): two nearest stations per site, the PSE 100+ profile verdict,
`/api/stations` and `top_stations`."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP
from sqlalchemy import text

from dclh_api import stations as api_stations
from dclh_pipeline.config import load_scoring
from dclh_pipeline.db import session_scope
from dclh_pipeline.plan_refresh import reprofile_sites
from dclh_pipeline.station_link import backfill_node_ids
from tests.unit.test_mcp_tools import call
from tests.unit.test_mcp_tools_db import anyio_backend, mcp  # noqa: F401 - fixtures
from tests.unit.test_scoring_run import X0, Y0
from tests.unit.test_sites_db import client, places, seeded  # noqa: F401 - fixtures

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

NEAR, FAR, CUSTOMER, EMPTY = 9001, 9002, 9003, 9004


def _station(osm_id: int, name: str, x: float, y: float, station_class: str) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO substations (osm_id, name, operator, cls, confidence, station_class, voltages, geom) "
                "VALUES (:id, :name, 'PSE', 'NODE_220_400', 'estimated', :cls, '{400000,220000}', "
                "ST_SetSRID(ST_MakePoint(:x, :y), 2180))"
            ),
            {"id": osm_id, "name": name, "cls": station_class, "x": x, "y": y},
        )


def _line(osm_id: int, voltage: int, start: tuple[float, float], end: tuple[float, float]) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO lines (osm_id, voltage, confidence, geom) VALUES (:id, :v, 'estimated', "
                "ST_SetSRID(ST_MakeLine(ST_MakePoint(:x0, :y0), ST_MakePoint(:x1, :y1)), 2180))"
            ),
            {"id": osm_id, "v": voltage, "x0": start[0], "y0": start[1], "x1": end[0], "y1": end[1]},
        )


@pytest.fixture
def stations(seeded: None) -> Iterator[None]:  # noqa: F811
    """NEAR is about 5 and 9 km from the two kept sites, FAR 30 km west of them with no site in range, CUSTOMER is
    a closer customer switchyard that must be ignored, EMPTY an operator station nobody is near."""
    with session_scope() as session:
        session.execute(
            text("UPDATE sites SET node_osm_id = NULL, node_km = NULL, node2_osm_id = NULL, node2_km = NULL")
        )
    _station(NEAR, "Stacja Bliska", X0 + 10_000, Y0, "operator_gpz")
    _station(FAR, "Stacja Daleka", X0 - 30_000, Y0, "operator_gpz")
    _station(CUSTOMER, "Rozdzielnia zakładu", X0 - 500, Y0, "customer")
    _station(EMPTY, "Stacja Pusta", X0 + 200_000, Y0, "operator_gpz")
    # Two 400 kV lines end at NEAR, one 110 kV line too (does not count), one 400 kV line passes 2 km away.
    _line(1, 400_000, (X0 + 10_100, Y0), (X0 + 60_000, Y0))
    _line(2, 220_000, (X0 + 10_000, Y0 - 100), (X0 + 10_000, Y0 - 50_000))
    _line(3, 110_000, (X0 + 9_900, Y0), (X0 + 9_900, Y0 + 20_000))
    _line(4, 400_000, (X0 + 12_000, Y0 - 9_000), (X0 + 12_000, Y0 + 9_000))
    yield
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))
        session.execute(text("DELETE FROM lines"))
        session.execute(text("DELETE FROM substations"))


def _links() -> dict[str, int | None]:
    with session_scope() as session:
        return dict(
            session.execute(text("SELECT site_id, node_osm_id FROM sites WHERE kind = 'standard'")).all()
        )


def _pairs() -> set[tuple[int | None, int | None]]:
    """(nearest, second) station of every standard site."""
    with session_scope() as session:
        return {
            (a, b)
            for a, b in session.execute(
                text("SELECT node_osm_id, node2_osm_id FROM sites WHERE kind = 'standard'")
            )
        }


def _verdicts(column: str = "verdict_pse100") -> dict[int, str | None]:
    """Verdict of the PSE 100+ profile per site, keyed by the rounded area (32 ha and 15 ha)."""
    with session_scope() as session:
        return {
            int(a): v
            for a, v in session.execute(
                text(f"SELECT round(area_ha::numeric), {column} FROM sites WHERE NOT excluded")
            )
        }


def test_backfill_links_each_site_to_the_nearest_operator_station(stations: None) -> None:
    sites = _links()
    assert set(sites.values()) == {None}

    dry = backfill_node_ids(dry_run=True)
    assert dry.sites == len(sites)
    assert set(_links().values()) == {None}

    done = backfill_node_ids()
    assert done.sites == done.linked == len(sites)
    # NEAR beats FAR; the closer customer switchyard is not a PSE station. FAR is the second station.
    assert set(_links().values()) == {NEAR}
    assert _pairs() == {(NEAR, FAR)}
    with session_scope() as session:
        near_km, far_km = session.execute(
            text("SELECT min(node_km), min(node2_km) FROM sites WHERE kind = 'standard'")
        ).one()
    assert 4 < near_km < 11 and 25 < far_km < 45  # NEAR 10 km east of X0, FAR 30 km west
    # Nothing is left to do on a rerun.
    assert backfill_node_ids().sites == 0


def test_a_site_nearer_to_the_far_station_gets_that_one(stations: None) -> None:
    with session_scope() as session:
        session.execute(
            text("UPDATE substations SET geom = ST_SetSRID(ST_MakePoint(:x, :y), 2180) WHERE osm_id = :id"),
            {"x": X0 - 300, "y": Y0, "id": FAR},
        )
    backfill_node_ids()
    # The 32 ha site beside the grid is now nearest to FAR; the 15 ha one 5 km east still to NEAR.
    with session_scope() as session:
        linked = dict(
            session.execute(
                text("SELECT round(area_ha::numeric), node_osm_id FROM sites WHERE NOT excluded")
            ).all()
        )
    assert linked == {32: FAR, 15: NEAR}
    assert _pairs() == {(FAR, NEAR), (NEAR, FAR)}  # each site's second station is the other one


def test_the_search_stores_the_stations_and_the_pse100_verdict(stations: None) -> None:
    from datetime import UTC, datetime

    from dclh_pipeline.scoring.run import score_candidates, write_sites
    from tests.unit.test_scoring_run import layers, parcel_sites
    from tests.unit.test_sites_db import CFG

    with session_scope() as session:
        write_sites(
            session,
            score_candidates(parcel_sites(), layers(), CFG),
            scored_at=datetime(2026, 10, 10, tzinfo=UTC),
            powiat="1421",
        )
    assert set(_links().values()) == {NEAR}
    assert _pairs() == {(NEAR, FAR)}
    # FAR is 30+ km away: no second station within 20 km. NEAR is within 10 km, so the grid rule blocks no site
    # (owner, 2.01.2027), and the verdict asks about the second feed.
    assert "green" not in _verdicts().values()
    with session_scope() as session:
        profile = session.scalar(text("SELECT profiles -> 'pse100' FROM sites WHERE area_ha > 30"))
    assert "pse_stations" not in {b["key"] for b in profile["blockers"]}
    assert "pse_second_station" in {c["key"] for c in profile["to_check"]}


def test_one_station_past_the_limit_still_rejects(stations: None) -> None:
    with session_scope() as session:
        session.execute(
            text("UPDATE substations SET geom = ST_SetSRID(ST_MakePoint(:x, :y), 2180) WHERE osm_id = :id"),
            {"x": X0 + 18_000, "y": Y0, "id": NEAR},
        )
    backfill_node_ids()
    assert reprofile_sites() >= 2
    with session_scope() as session:
        blockers = session.scalar(
            text("SELECT profiles -> 'pse100' -> 'blockers' FROM sites WHERE area_ha > 30")
        )
    assert any("brak drugiej niezależnej stacji PSE" in b["text_pl"] for b in blockers)


def test_a_second_station_in_range_lets_the_big_site_through(stations: None) -> None:
    with session_scope() as session:
        session.execute(
            text("UPDATE substations SET geom = ST_SetSRID(ST_MakePoint(:x, :y), 2180) WHERE osm_id = :id"),
            {"x": X0 - 8_000, "y": Y0, "id": FAR},
        )
    backfill_node_ids()
    assert reprofile_sites() >= 2
    verdicts = _verdicts()
    # Both sites have two stations within 20 km, so the grid rule blocks neither.
    assert verdicts[32] != "red" and verdicts[15] != "red"
    with session_scope() as session:
        positive = session.scalar(
            text(
                "SELECT profiles -> 'pse100' -> 'positives' -> 0 ->> 'text_pl' FROM sites WHERE area_ha > 30"
            )
        )
        # The other two profiles are untouched by the new one.
        assert session.scalar(text("SELECT count(*) FROM sites WHERE verdict_built IS NULL")) == 0
    assert positive is not None and "dwie niezależne stacje PSE 220/400 kV" in positive


def test_unknown_distances_are_manual_not_red(stations: None) -> None:
    assert reprofile_sites() >= 2  # nothing backfilled yet: the stations are unknown
    assert _verdicts()[32] == "manual"


def _rows(client: TestClient, **params: Any) -> dict[str, Any]:  # noqa: F811
    body = client.get("/api/stations", params=params).json()
    assert isinstance(body, dict)
    return body


def test_station_counts_match_the_site_list_for_the_same_node(
    stations: None,
    client: TestClient,  # noqa: F811
) -> None:
    backfill_node_ids()
    # The list filter measures the nearest node of any class, the customer switchyard here; give it the distance
    # to the linked station, so both sides describe the same node.
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites s SET dist_node_km = ST_Distance(s.geom, n.geom) / 1000 "
                "FROM substations n WHERE n.osm_id = s.node_osm_id"
            )
        )
    for max_km in (3.0, 6.0, 20.0):
        body = _rows(client, min_mw=0, max_km=max_km)
        listed = client.get(
            "/api/sites", params={"min_mw": 0, "min_ha": 0, "max_node_km": max_km, "limit": 200}
        ).json()["items"]
        with session_scope() as session:
            on_near = {
                r[0]
                for r in session.execute(
                    text("SELECT site_id FROM sites WHERE node_osm_id = :n"), {"n": NEAR}
                )
            }
        expected = {i["site_id"] for i in listed} & on_near
        if not expected:
            assert body["items"] == []
            continue
        (row,) = body["items"]
        assert row["station_id"] == NEAR
        assert row["sites"] == len(expected)
        assert sum(row["verdicts"].values()) == row["sites"]
        paged = client.get(f"/api/stations/{NEAR}/sites", params={"min_mw": 0, "max_km": max_km}).json()
        assert {s["site_id"] for s in paged["items"]} == expected
        dists = [s["dist_km"] for s in paged["items"]]
        assert dists == sorted(dists)
        assert all(d <= max_km for d in dists)
    # The wide range finds both kept sites (5 and 9 km), the 3 km range none.
    assert _rows(client, min_mw=0, max_km=3)["total"] == 0
    assert _rows(client, min_mw=0, max_km=20)["items"][0]["sites"] == 2


def test_station_row_lines_rules_and_filters(
    stations: None,
    client: TestClient,  # noqa: F811
) -> None:
    backfill_node_ids()
    body = _rows(client, min_mw=0)
    assert (
        body["rules"]["max_km"] == 20
        and body["rules"]["min_stations"] == 2
        and "min_lines" not in body["rules"]
    )
    assert body["rules"]["voltage_110_qualifies"] is False and body["rules"]["verified"] is False
    (row,) = body["items"]  # FAR, CUSTOMER and EMPTY have no site linked to them
    assert row["name"] == "Stacja Bliska" and row["voltages_kv"] == [400, 220]
    # 400 and 220 kV ends count; the 110 kV line and the 400 kV line passing 2 km away do not.
    assert row["lines"] == 2 and "two_lines" not in row and row["lines_confidence"] == "estimated"
    assert "brak danych o mocy" in row["capacity_note"]
    assert row["qualifying_sites"] >= 1 and row["qualifying_ha"] > 0
    assert 1 <= len(row["best_sites"]) <= body["rules"]["best_sites"]
    scores = [s["score"] for s in row["best_sites"]]
    assert scores == sorted(scores, reverse=True)
    # FAR is out of range of every site, so none has a second station; the counts say so.
    assert row["two_station_sites"] == 0 and row["two_station_ha"] == 0
    assert all(not s["two_stations"] and s["second_station_id"] == FAR for s in row["best_sites"] + [])
    # The default 100 MW leaves only the 32 ha site (192 MW); a larger bar leaves none.
    assert _rows(client)["items"][0]["sites"] == 1
    assert _rows(client, min_mw=1000)["items"] == []
    assert client.get("/api/stations", params={"max_km": 0}).status_code == 422


@pytest.mark.anyio
async def test_top_stations_tool_matches_the_api(
    stations: None,
    client: TestClient,  # noqa: F811
    mcp: FastMCP,  # noqa: F811
) -> None:
    backfill_node_ids()
    for params in ({"min_mw": 0}, {"min_mw": 0, "max_km": 6}, {}):
        api = _rows(client, **params)
        tool = await call(mcp, "top_stations", **params)
        assert tool["total"] == api["total"]
        assert tool["rules"] == api["rules"]
        keys = (
            "station_id",
            "name",
            "lines",
            "sites",
            "verdicts",
            "qualifying_ha",
            "qualifying_sites",
            "two_station_sites",
            "two_station_ha",
        )
        assert [{k: i[k] for k in keys} for i in tool["items"]] == [
            {k: i[k] for k in keys} for i in api["items"]
        ]
        for t, a in zip(tool["items"], api["items"], strict=True):
            assert [s["site_id"] for s in t["best_sites"]] == [s["site_id"] for s in a["best_sites"]]
            assert all(s["url"].endswith(f"/lokalizacje/{s['site_id']}") for s in t["best_sites"])
    limited = await call(mcp, "top_stations", min_mw=0, limit=1)
    assert len(limited["items"]) == 1


def test_two_station_counts_follow_the_second_station(
    stations: None,
    client: TestClient,  # noqa: F811
) -> None:
    with session_scope() as session:
        session.execute(
            text("UPDATE substations SET geom = ST_SetSRID(ST_MakePoint(:x, :y), 2180) WHERE osm_id = :id"),
            {"x": X0 - 8_000, "y": Y0, "id": FAR},
        )
    backfill_node_ids()
    reprofile_sites()
    rows = {r["station_id"]: r for r in _rows(client, min_mw=0)["items"]}
    # The 32 ha site beside the grid is nearest to FAR now, the 15 ha one to NEAR; both see the other station.
    assert {k: (r["sites"], r["two_station_sites"]) for k, r in rows.items()} == {FAR: (1, 1), NEAR: (1, 1)}
    assert sum(r["two_station_ha"] for r in rows.values()) == pytest.approx(47, abs=1)
    big = rows[FAR]["best_sites"][0]
    assert big["two_stations"] is True and big["second_station_id"] == NEAR
    assert big["second_station_name"] == "Stacja Bliska" and 0 < big["second_station_km"] <= 20
    # The ranking puts the station with more two-station land first.
    assert list(rows) == [FAR, NEAR]
    # A shorter range leaves the second station out of reach.
    assert all(r["two_station_sites"] == 0 for r in _rows(client, min_mw=0, max_km=3)["items"])


def test_a_station_beside_the_first_is_not_independent(stations: None) -> None:
    """One substation held as two OSM points (Świebodzice, 329 m): the second station is the next one beyond 1 km."""
    with session_scope() as session:
        session.execute(
            text("DELETE FROM substations WHERE osm_id IN (:far, :cust, :empty)"),
            {"far": FAR, "cust": CUSTOMER, "empty": EMPTY},
        )
    _station(9101, "Bliźniak", X0 + 10_329, Y0, "operator_gpz")  # 329 m from NEAR
    _station(9102, "Trzecia", X0 + 20_000, Y0, "operator_gpz")  # 10 km from NEAR
    backfill_node_ids()
    assert _pairs() == {(NEAR, 9102)}  # not (NEAR, 9101)
    with session_scope() as session:
        km = session.scalar(text("SELECT max(node2_km) FROM sites WHERE kind = 'standard'"))
    assert km is not None and 10 < km < 20
    # A smaller separation makes the twin count; --redo applies it to sites that are already filled.
    from unittest import mock

    from dclh_pipeline import station_link

    with mock.patch.object(station_link, "_sep_m", return_value=100.0):
        assert backfill_node_ids().sites == 0  # nothing to fill without redo
        assert backfill_node_ids(redo=True).sites > 0
    assert _pairs() == {(NEAR, 9101)}
    # The search writes the same pair as the backfill.
    backfill_node_ids(redo=True)
    assert _pairs() == {(NEAR, 9102)}


def _store_res_and_notes() -> None:
    from datetime import UTC, datetime

    import pandas as pd

    from dclh_pipeline.station_info import StationRes, store_station_notes, store_station_res

    with session_scope() as session:
        store_station_res(
            session,
            [StationRes(NEAR, 120.44, 45.0, 60, 3), StationRes(FAR, 0.0, 0.0, 0, 0)],
            radius_km=30.0,
            as_of=datetime(2026, 12, 1, tzinfo=UTC),
        )
        store_station_notes(
            session,
            pd.DataFrame(
                [
                    {
                        "osm_id": NEAR,
                        "name": "x",
                        "modernised_year": 2019,
                        "sections": "2 sekcje",
                        "note": "Rozbudowa",
                        "date": None,
                        "source": "PSE",
                    }
                ]
            ),
        )


def test_station_rows_carry_res_and_notes_and_the_tile_view_too(
    stations: None,
    client: TestClient,  # noqa: F811
) -> None:
    backfill_node_ids()
    before = _rows(client, min_mw=0)["items"][0]
    assert before["res"] is None and before["notes"] is None  # nothing backfilled yet
    _store_res_and_notes()
    row = _rows(client, min_mw=0)["items"][0]
    assert row["station_id"] == NEAR
    assert row["res"] == {
        "wind_mw": 120.4, "solar_mw": 45.0, "wind_objects": 60, "solar_objects": 3, "radius_km": 30.0,
        "source_id": "osm_power", "as_of": "2026-12-01", "confidence": "estimated", "verified": False,
    }  # fmt: skip
    assert row["notes"] == {
        "modernised_year": 2019, "sections": "2 sekcje", "note": "Rozbudowa", "date": None, "source": "PSE"
    }  # fmt: skip
    # The ranking does not read them: the same order and counts as before.
    assert {k: row[k] for k in ("sites", "qualifying_ha")} == {
        k: before[k] for k in ("sites", "qualifying_ha")
    }
    with session_scope() as session:
        tile = session.execute(
            text(
                "SELECT res_wind_mw, res_solar_mw, res_km, station_note FROM tiles.substations WHERE osm_id = :i"
            ),
            {"i": NEAR},
        ).one()
        bare = session.execute(
            text("SELECT res_wind_mw, station_note FROM tiles.substations WHERE osm_id = :i"), {"i": EMPTY}
        ).one()
    assert tuple(tile) == (pytest.approx(120.44), 45.0, 30.0, "Rozbudowa") and tuple(bare) == (None, None)


@pytest.mark.anyio
async def test_top_stations_tool_carries_the_same_res_and_notes(
    stations: None,
    client: TestClient,  # noqa: F811
    mcp: FastMCP,  # noqa: F811
) -> None:
    backfill_node_ids()
    _store_res_and_notes()
    api = _rows(client, min_mw=0)["items"][0]
    tool = (await call(mcp, "top_stations", min_mw=0))["items"][0]
    assert tool["res"] == api["res"] and tool["notes"] == api["notes"]


def test_choczewo_distance_needs_the_voivodeship_and_the_range(stations: None) -> None:
    from dclh_api.routers.rtb import choczewo_distance_km

    cfg = load_scoring()
    with session_scope() as session:
        site_id, powiat = session.execute(
            text("SELECT site_id, powiat FROM sites WHERE NOT excluded LIMIT 1")
        ).one()
        aimed = cfg.model_copy(
            update={
                "rtb": cfg.rtb.model_copy(
                    update={"choczewo_station_osm_id": NEAR, "choczewo_voivodeship_teryt": powiat[:2]}
                )
            }
        )
        km = choczewo_distance_km(session, site_id, aimed)
        assert km is not None and 0 < km <= 60
        # Another voivodeship, a station out of range or a station not in the grid: no note.
        other = aimed.model_copy(
            update={"rtb": aimed.rtb.model_copy(update={"choczewo_voivodeship_teryt": "22"})}
        )
        assert choczewo_distance_km(session, site_id, other) is None
        far = aimed.model_copy(
            update={"rtb": aimed.rtb.model_copy(update={"choczewo_station_osm_id": EMPTY})}
        )
        assert choczewo_distance_km(session, site_id, far) is None
        gone = aimed.model_copy(update={"rtb": aimed.rtb.model_copy(update={"choczewo_station_osm_id": 1})})
        assert choczewo_distance_km(session, site_id, gone) is None


def _two_stations_in_range() -> None:
    """FAR moves to 8 km west: the 32 ha site belongs to FAR, the 15 ha one to NEAR, both see two stations."""
    with session_scope() as session:
        session.execute(
            text("UPDATE substations SET geom = ST_SetSRID(ST_MakePoint(:x, :y), 2180) WHERE osm_id = :id"),
            {"x": X0 - 8_000, "y": Y0, "id": FAR},
        )
    backfill_node_ids()


def _set_verdict(node: int, verdict: str | None) -> None:
    with session_scope() as session:
        session.execute(
            text("UPDATE sites SET verdict_pse100 = :v WHERE node_osm_id = :n AND kind = 'standard'"),
            {"v": verdict, "n": node},
        )


def test_rejected_land_never_lifts_a_station(stations: None, client: TestClient) -> None:  # noqa: F811
    _two_stations_in_range()
    # FAR has twice the land, but it is rejected; NEAR has a site to act on.
    _set_verdict(FAR, "red")
    _set_verdict(NEAR, "yellow")
    rows = _rows(client, min_mw=0)["items"]
    assert [r["station_id"] for r in rows] == [NEAR, FAR]
    assert [(r["promising_sites"], r["to_verify_ha"]) for r in rows] == [(1, 0), (0, 0)]
    # Land to verify beats rejected land, a promising site beats land to verify; no verdict means "manual".
    _set_verdict(NEAR, "red")
    _set_verdict(FAR, None)
    rows = _rows(client, min_mw=0)["items"]
    assert [r["station_id"] for r in rows] == [FAR, NEAR] and rows[0]["to_verify_ha"] == pytest.approx(
        32, abs=1
    )
    _set_verdict(NEAR, "yellow")
    assert [r["station_id"] for r in _rows(client, min_mw=0)["items"]] == [NEAR, FAR]


def test_station_sites_by_verdict_group_and_page(stations: None, client: TestClient) -> None:  # noqa: F811
    backfill_node_ids()  # both sites belong to NEAR
    url = f"/api/stations/{NEAR}/sites"

    def ids(**params: Any) -> tuple[int, list[str]]:
        body = client.get(url, params={"min_mw": 0, **params}).json()
        return body["total"], [s["site_id"] for s in body["items"]]

    _set_verdict(NEAR, "yellow")
    with session_scope() as session:
        best, other = session.scalars(
            text("SELECT site_id FROM sites WHERE NOT excluded ORDER BY score DESC, site_id")
        ).all()
    assert ids(group="promising") == (2, [best, other])
    # A green site goes before a yellow one with a higher score.
    with session_scope() as session:
        session.execute(text("UPDATE sites SET verdict_pse100 = 'green' WHERE site_id = :s"), {"s": other})
    assert ids(group="promising") == (2, [other, best])
    assert ids(group="promising", limit=1, offset=1) == (2, [best])  # the total stays the whole group
    with session_scope() as session:
        session.execute(text("UPDATE sites SET verdict_pse100 = NULL WHERE site_id = :s"), {"s": other})
    assert ids(group="manual") == (1, [other]) and ids(group="red") == (0, [])
    assert ids()[0] == 2
    assert client.get(url, params={"group": "blue"}).status_code == 422


def test_rows_name_the_voivodeship_the_gmina_and_the_second_station_point(
    stations: None,
    places: None,  # noqa: F811
    client: TestClient,  # noqa: F811
) -> None:
    _two_stations_in_range()
    with session_scope() as session:
        units = {
            (r.site_id, r.level): r.name
            for r in session.execute(
                text(
                    "SELECT s.site_id, a.level, a.name FROM sites s JOIN admin_units a "
                    "ON ST_Covers(a.geom, ST_PointOnSurface(s.geom)) WHERE NOT s.excluded"
                )
            )
        }
    rows = {r["station_id"]: r for r in _rows(client, min_mw=0)["items"]}
    assert {r["voivodeship"] for r in rows.values()} & set(units.values())
    (site,) = client.get(f"/api/stations/{FAR}/sites", params={"min_mw": 0}).json()["items"]
    assert site["gmina"] is not None and site["gmina"] == units[(site["site_id"], "gmina")]
    assert site["second_station_lat"] == pytest.approx(rows[NEAR]["lat"])
    assert site["second_station_lon"] == pytest.approx(rows[NEAR]["lon"])


def test_the_station_list_reads_the_config_once(
    stations: None,
    client: TestClient,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Parsing scoring.yaml takes about 20 ms; once per station made the list a second slower (22.12.2026).
    _two_stations_in_range()
    _store_res_and_notes()
    calls = []

    def counted() -> Any:
        calls.append(1)
        return load_scoring()

    monkeypatch.setattr("dclh_api.stations.load_scoring", counted)
    rows = _rows(client, min_mw=0)["items"]
    assert len(rows) == 2 and any(r["res"] for r in rows)
    assert len(calls) == 1


def test_list_and_site_list_use_the_stored_distance(stations: None, client: TestClient) -> None:  # noqa: F811
    _two_stations_in_range()
    with session_scope() as session:
        session.execute(text("UPDATE sites SET node_km = 25 WHERE node_osm_id = :n"), {"n": NEAR})
    assert [r["station_id"] for r in _rows(client, min_mw=0)["items"]] == [FAR]
    assert client.get(f"/api/stations/{NEAR}/sites", params={"min_mw": 0}).json()["total"] == 0


def test_counting_reads_only_columns_of_the_covering_index(stations: None) -> None:
    # Checked by column, not by query plan: whether Postgres reads the table for a column that only a dropped join
    # uses depends on its version (16.9 on production does, 16.16 does not).
    with session_scope() as session:
        index = str(session.scalar(text("SELECT pg_get_indexdef('sites_node_kept_ix'::regclass)")))
    held = set(re.findall(r"\w+", index))
    used = set(re.findall(r"\bs\.(\w+)", api_stations._in_range("pse100")))
    assert {"node_km", "score", "verdict_pse100"} <= used
    assert used <= held, used - held
