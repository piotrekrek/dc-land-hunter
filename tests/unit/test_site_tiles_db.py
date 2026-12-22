"""The site tiles of "Mapa i lista": the same sites as the list, as points or outlines (real PostGIS)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from dclh_api.main import create_app
from dclh_api.routers import sites
from dclh_api.security import current_user
from dclh_pipeline.db import session_scope
from dclh_pipeline.db.models import UserRow

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

# Web Mercator tile z=8 with Bolesławiec and the country to its east; the z=12 tile holds site "a" alone.
FAR = "8/139/85"

DETAIL = json.dumps({"score": {"items": []}})  # the least a list row needs


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[current_user] = lambda: UserRow(email="t@example.org", role="member")
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_sites() -> Iterator[None]:
    def wipe() -> None:
        with session_scope() as session:
            session.execute(text("DELETE FROM sites"))

    wipe()
    yield
    wipe()


def add_site(site_id: str, lon: float, lat: float, verdict: str = "yellow", **over: object) -> None:
    values = {"mw": 72, "excluded": False, "powiat": "0201", "kind": "standard", "profiles": "{}"} | over
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO sites (site_id, parcel_ids, area_ha, compactness, estimated_mw, score, upside_score, "
                "completeness, excluded, grid_badge, large_campus, split_suggested, detail, scored_at, geom, powiat, "
                "kind, profiles, verdict_built, verdict_container) "
                "SELECT :id, ARRAY['p'], 12, 0.5, :mw, 50, 0, 0.5, :excluded, 'Bliskość sieci', false, false, CAST(:detail AS jsonb), now(), "
                "ST_Buffer(ST_Transform(ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 2180), 150), :powiat, "
                ":kind, CAST(:profiles AS jsonb), :verdict, :verdict"
            ),
            {"id": site_id, "lon": lon, "lat": lat, "verdict": verdict, "detail": DETAIL, **values},
        )


def tile(client: TestClient, zxy: str, **params: str) -> bytes:
    response = client.get(f"/api/site-tiles/{zxy}", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    return response.content


def tile_at(lon: float, lat: float, z: int) -> str:
    with session_scope() as session:
        x, y = session.execute(
            text(
                "SELECT floor((ST_X(p) / 40075016.6856 + 0.5) * 2 ^ :z)::int, "
                "floor((0.5 - ST_Y(p) / 40075016.6856) * 2 ^ :z)::int "
                "FROM ST_Transform(ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 3857) p"
            ),
            {"lon": lon, "lat": lat, "z": z},
        ).one()
    return f"{z}/{x}/{y}"


def test_the_tile_shows_exactly_the_sites_the_list_shows(client: TestClient) -> None:
    frozen = json.dumps({"built": {"to_check": [{"key": "zoning_frozen"}]}})
    add_site("good", 15.57, 51.26)
    add_site("rejected", 15.60, 51.27, "red")
    add_site("unknown", 15.90, 51.10, "manual", profiles=frozen)
    add_site("weak", 15.70, 51.20, mw=30)
    add_site("excluded", 15.75, 51.20, excluded=True)
    add_site("small", 15.80, 51.20, kind="small")
    add_site("elsewhere", 15.72, 51.21, powiat="0202")
    names = ["good", "rejected", "unknown", "weak", "excluded", "small", "elsewhere"]
    for params in (
        {},
        {"group": "promising"},
        {"group": "manual", "profile": "built"},
        {"group": "red"},
        {"min_mw": "60"},
        {"include_excluded": "true"},
        {"powiat": "0202"},
        {"frozen_gmina": "true"},
    ):
        listed = {i["site_id"] for i in client.get("/api/sites", params=params).json()["items"]}
        drawn = tile(client, FAR, **params)
        assert {n for n in names if n.encode() in drawn} == listed, params


def test_points_when_zoomed_out_and_outlines_when_close(client: TestClient) -> None:
    add_site("a", 15.57, 51.26)
    assert b"site_points" in tile(client, tile_at(15.57, 51.26, sites.SITE_OUTLINE_ZOOM - 1))
    close = tile(client, tile_at(15.57, 51.26, sites.SITE_OUTLINE_ZOOM))
    assert b"site_points" not in close and b"sites" in close and b"promising" in close


def test_a_crowded_tile_counts_its_sites_on_a_grid(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_site("near-1", 15.570, 51.260, "red")
    add_site("near-2", 15.575, 51.262)
    add_site("alone", 15.900, 51.100, "manual")  # about 25 km east: another cell
    monkeypatch.setattr(sites, "MAX_TILE_POINTS", 2)
    crowded = tile(client, FAR)
    # The two neighbours become one nameless bubble with the better tone; the site alone in its cell keeps its name.
    assert b"near-" not in crowded and b"alone" in crowded
    assert b"promising" in crowded and b"manual" in crowded and b"red" not in crowded


@pytest.mark.parametrize("z", [0, 3, 6])
def test_every_site_lands_in_exactly_one_tile_of_a_zoom(client: TestClient, z: int) -> None:
    # Tiles of zoom 0 and 3 are far bigger than Poland: a box in EPSG:2180 would drop every site there.
    add_site("site-west", 15.57, 51.26)
    add_site("site-east", 21.00, 52.20)
    for site_id, lon, lat in (("site-west", 15.57, 51.26), ("site-east", 21.00, 52.20)):
        _, tx, ty = (int(n) for n in tile_at(lon, lat, z).split("/"))
        around = [(x, y) for x in range(tx - 1, tx + 2) for y in range(ty - 1, ty + 2)]
        inside = [(x, y) for x, y in around if 0 <= x < 2**z and 0 <= y < 2**z]
        assert [t for t in inside if site_id.encode() in tile(client, f"{z}/{t[0]}/{t[1]}")] == [(tx, ty)]


def test_a_site_on_the_curved_edge_of_a_wide_tile_is_not_lost(client: TestClient) -> None:
    # Just inside the south edge of a z=5 tile (11.25 degrees wide), near its middle: about 40 km below the straight
    # line between the tile's corners in EPSG:2180.
    _, x, y = (int(n) for n in tile_at(17.0, 52.0, 5).split("/"))
    with session_scope() as session:
        lat = session.execute(
            text("SELECT ST_YMin(ST_Transform(ST_TileEnvelope(5, :x, :y), 4326))"), {"x": x, "y": y}
        ).scalar_one()
    add_site("site-edge", 18.0, lat + 0.01)
    assert b"site-edge" in tile(client, f"5/{x}/{y}")


def test_empty_and_impossible_tiles(client: TestClient) -> None:
    # Far from Poland EPSG:2180 is not defined, but a tile there is still only empty.
    assert tile(client, "8/0/0") == tile(client, "6/17/31") == tile(client, "14/0/0") == b""
    assert client.get("/api/site-tiles/3/8/0").status_code == 404
    assert client.get("/api/site-tiles/3/0/0", params={"group": "best"}).status_code == 422


def test_tiles_need_a_signed_in_user() -> None:
    with TestClient(create_app()) as anonymous:
        assert anonymous.get(f"/api/site-tiles/{FAR}").status_code == 401


@pytest.mark.parametrize("profile", [None, "built", "container", "pse100"])
def test_the_promising_sites_are_found_through_the_verdict_indexes(profile: str | None) -> None:
    # About 500 of 100k sites are promising: behind the group's CASE no index helps and every site is read.
    chosen = sites.site_filter(profile=profile, group="promising", max_node_km=None)  # type: ignore[arg-type]
    names = [f"sites_verdict_{p}_ix" for p in ([profile] if profile else ["built", "container"])]
    with session_scope() as session:
        others = session.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'sites' AND indexname <> 'sites_pkey' "
                "AND NOT indexname = ANY(:names)"
            ),
            {"names": names},
        ).scalars()
        for name in list(others):
            session.execute(text(f'DROP INDEX "{name}"'))
        session.execute(text("SET LOCAL enable_seqscan = off"))
        explain = text(f"EXPLAIN SELECT geom FROM sites {chosen.where_group}")
        plan = "\n".join(row[0] for row in session.execute(explain, chosen.params))
        session.rollback()
    assert all(name in plan for name in names), plan


def test_the_map_point_follows_the_outline() -> None:
    # A trigger keeps it, so no writer of `sites` can forget it: a site without the point would miss from the map.
    add_site("site-a", 15.57, 51.26)
    off = text(
        "SELECT ST_Distance(ST_SetSRID(ST_MakePoint(map_x, map_y), 3857), ST_Transform(ST_Centroid(geom), 3857)) "
        "FROM sites WHERE site_id = 'site-a'"
    )
    with session_scope() as session:
        assert session.execute(off).scalar_one() == pytest.approx(0, abs=1e-6)
        session.execute(text("UPDATE sites SET geom = ST_Translate(geom, 5000, 0) WHERE site_id = 'site-a'"))
        assert session.execute(off).scalar_one() == pytest.approx(0, abs=1e-6)


@pytest.mark.parametrize("group", [None, "manual", "red"])
@pytest.mark.parametrize("profile", [None, "built", "pse100"])
def test_a_tile_of_points_is_read_from_its_index_alone(profile: str | None, group: str | None) -> None:
    # A wide tile covers nearly 100k sites: reading their rows, let alone their outlines, takes seconds.
    chosen = sites.site_filter(  # type: ignore[arg-type]
        profile=profile, group=group, voivodeship="02", max_node_km=15
    )
    sql = sites._TILE_POINTS.replace("{tone}", chosen.group_sql).replace("{where}", chosen.where_group)
    with session_scope() as session:
        others = session.execute(
            text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'sites' "
                "AND indexname NOT IN ('sites_pkey', 'sites_map_ix')"
            )
        ).scalars()
        for name in list(others):
            session.execute(text(f'DROP INDEX "{name}"'))
        session.execute(text("SET LOCAL enable_seqscan = off"))
        session.execute(text("SET LOCAL enable_bitmapscan = off"))
        params = {**chosen.params, "z": 5, "x": 17, "y": 10, "max_points": 800}
        plan = "\n".join(row[0] for row in session.execute(text(f"EXPLAIN {sql}"), params))
        session.rollback()
    assert "Index Only Scan using sites_map_ix" in plan, plan
