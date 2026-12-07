"""`max_node_km` (PLAN.md C2): the web list API and the MCP tools keep the same sites near a 220/400 kV node."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp import FastMCP
from sqlalchemy import text

from dclh_pipeline.db import session_scope
from dclh_pipeline.scoring.run import score_candidates, write_sites
from dclh_pipeline.scoring.types import Fact
from tests.unit.test_mcp_tools import call
from tests.unit.test_mcp_tools_db import anyio_backend, mcp  # noqa: F401 - fixtures
from tests.unit.test_scoring_run import CFG, layers, parcel_sites
from tests.unit.test_sites_db import SCORED_AT, client, seeded  # noqa: F401 - fixtures

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

_MIGRATION = Path(__file__).parents[2] / "api" / "alembic" / "versions" / "0022_sites_node_distance.py"


def _backfill_sql() -> str:
    spec = importlib.util.spec_from_file_location("migration_0022", _MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module.BACKFILL)


def _set_node_km(site_id: str, km: float | None) -> None:
    """Rewrites the fact in the detail JSON, then copies it to the column with the migration's backfill."""
    fact = (
        "null"
        if km is None
        else (f'{{"value": {km}, "source_id": "osm_power", "as_of": null, "confidence": "estimated"}}')
    )
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{features,dist_node_220_400_km}', CAST(:f AS jsonb)) "
                "WHERE site_id = :id"
            ),
            {"f": fact, "id": site_id},
        )
        session.execute(text(f"{_backfill_sql()} AND site_id = :id"), {"id": site_id})


@pytest.fixture
def node_sites(seeded: None, client: TestClient) -> Iterator[dict[str, Any]]:  # noqa: F811
    """Three cases: a node at 5 km and one at 20 km (kept sites), and no fact at all (an excluded site, since
    the seed keeps two; the API lists it with `include_excluded`)."""
    every = {"min_mw": 0, "min_ha": 0, "limit": 200}
    items = client.get("/api/sites", params=every).json()["items"]
    excluded = client.get("/api/sites", params=every | {"include_excluded": "true"}).json()["items"]
    others = [i["site_id"] for i in excluded if i["excluded"]]
    assert len(items) >= 2 and others, "the seed must keep two sites and exclude one"
    near, far = (i["site_id"] for i in items[:2])
    unknown = others[0]
    _set_node_km(near, 5.0)
    _set_node_km(far, 20.0)
    _set_node_km(unknown, None)
    with session_scope() as session:
        rows = session.execute(
            text("SELECT site_id, dist_node_km FROM sites WHERE kind = 'standard' AND NOT excluded")
        ).all()
        all_rows = session.execute(
            text("SELECT site_id, dist_node_km FROM sites WHERE kind = 'standard'")
        ).all()
    yield {
        "near": near,
        "far": far,
        "unknown": unknown,
        "km": dict(rows),
        "all_km": dict(all_rows),
        "first": items[0],
    }
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))


def _expected(km: dict[str, float | None], limit: float) -> set[str]:
    return {site_id for site_id, d in km.items() if d is not None and d <= limit}


def test_the_search_writes_the_column_from_the_fact() -> None:
    scored = score_candidates(parcel_sites(), layers(), CFG)
    first, *rest = scored
    with_node = replace(first, features=replace(first.features, dist_node_220_400_km=Fact(7.5, "osm_power")))
    with session_scope() as session:
        write_sites(session, [with_node, *rest], scored_at=SCORED_AT, powiat="1421")
        rows = session.execute(
            text(
                "SELECT site_id, dist_node_km, "
                "(detail -> 'features' -> 'dist_node_220_400_km' ->> 'value')::float AS fact FROM sites"
            )
        ).all()
        session.execute(text("DELETE FROM sites"))
    assert {r.site_id: r.dist_node_km for r in rows}[first.site.site_id] == 7.5
    assert all(r.dist_node_km == r.fact for r in rows if r.fact is not None)
    assert all(r.dist_node_km is None for r in rows if r.fact is None)


def test_backfill_copies_the_fact_and_leaves_null_without_it(node_sites: dict[str, Any]) -> None:
    km = node_sites["all_km"]
    assert km[node_sites["near"]] == 5.0
    assert km[node_sites["far"]] == 20.0
    assert km[node_sites["unknown"]] is None


def test_api_keeps_sites_within_the_limit_and_drops_those_without_the_fact(
    node_sites: dict[str, Any],
    client: TestClient,  # noqa: F811
) -> None:
    base = {"min_mw": 0, "min_ha": 0, "limit": 200, "include_excluded": "true"}
    everything = client.get("/api/sites", params=base).json()
    got = client.get("/api/sites", params=base | {"max_node_km": 15}).json()
    ids = {i["site_id"] for i in got["items"]}
    assert ids == _expected(node_sites["all_km"], 15)
    assert node_sites["near"] in ids
    assert node_sites["far"] not in ids
    assert node_sites["unknown"] not in ids
    assert got["total"] == len(ids) < everything["total"]
    # Off by default: the same call without the filter is unchanged by the node values.
    assert client.get("/api/sites", params=base).json()["total"] == everything["total"]
    assert client.get("/api/sites", params=base | {"max_node_km": 0}).status_code == 422


@pytest.mark.anyio
async def test_mcp_tools_count_the_same_sites_as_the_api(
    node_sites: dict[str, Any],
    client: TestClient,  # noqa: F811
    mcp: FastMCP,  # noqa: F811
) -> None:
    for limit in (5.0, 15.0, 25.0):
        api_total = client.get("/api/sites", params={"min_mw": 0, "min_ha": 0, "max_node_km": limit}).json()[
            "total"
        ]
        assert api_total == len(_expected(node_sites["km"], limit))

        found = await call(mcp, "search_sites", min_mw=0, max_node_km=limit)
        assert found["total"] == api_total
        assert found["max_node_km"] == limit
        for profile_counts in found["verdict_counts"].values():
            assert sum(profile_counts.values()) == api_total

        first = node_sites["first"]
        near = await call(
            mcp, "sites_near", min_mw=0, lat=first["lat"], lon=first["lon"], radius_km=100, max_node_km=limit
        )
        assert near["total"] == api_total

        picks = await call(mcp, "top_picks", profile="built", min_mw=0, verdict=None, max_node_km=limit)
        allowed = _expected(node_sites["km"], limit)
        assert {s["site_id"] for s in picks["sites"]} <= allowed

    unfiltered = await call(mcp, "search_sites", min_mw=0)
    assert unfiltered["total"] == len(node_sites["km"])
    assert "max_node_km" not in unfiltered
