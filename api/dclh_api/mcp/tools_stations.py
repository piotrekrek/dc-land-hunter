"""`top_stations`: PSE 220/400 kV stations ranked by the land near them ("PSE 100+" beta view, PLAN.md E4).

The same rows as `GET /api/stations` (`dclh_api.stations`), with the site card links added for Claude.
"""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field
from sqlalchemy.exc import SQLAlchemyError

from dclh_api import stations
from dclh_api.mcp.context import GRID_NOTE, public_text, run_db, site_url
from dclh_api.mcp.tools_read import READ_ONLY

MAX_LIMIT = 30

NOTE = (
    "Tryb PSE 100+ jest w wersji beta, a reguły (config pse100) czekają na akceptację. "
    "Liczba linii 220/400 kV pochodzi z OpenStreetMap (szacunek). "
    "PSE nie publikuje wolnej mocy dla odbiorów, więc brak danych o mocy nie wyklucza stacji. "
    "Przyłączenie trwa co najmniej 3-4 lata."
)


def register(mcp: FastMCP, public_url: str) -> None:
    @mcp.tool(annotations=READ_ONLY)
    async def top_stations(
        max_km: Annotated[
            float | None,
            Field(gt=0, le=200, description="Station range in km (default: 20, the PSE 100+ rule)"),
        ] = None,
        min_mw: Annotated[
            float | None, Field(ge=0, description="Minimum estimated MW of a site (default: 100)")
        ] = None,
        limit: Annotated[int, Field(ge=1, description=f"Stations to return; capped at {MAX_LIMIT}")] = 10,
    ) -> dict[str, Any]:
        """PSE 220/400 kV stations worth checking for a 100 MW+ data centre ("które stacje PSE warto
        sprawdzić?"): stations with sites of `min_mw` or more within `max_km`, best first (qualifying land,
        then 220/400 kV lines entering, then the best site's score). Each row has the lines count (OSM, an
        estimate), the sites by verdict and the best sites with their `url`."""

        def query(session: Any, _user: Any) -> dict[str, Any]:
            return stations.top_stations(
                session, max_km=max_km, min_mw=min_mw, limit=max(1, min(limit, MAX_LIMIT))
            )

        try:
            result = await run_db(query)
        except SQLAlchemyError as exc:
            raise ToolError("Baza danych jest niedostępna.") from exc
        for item in result["items"]:
            item["name"] = public_text(item["name"])
            item["operator"] = public_text(item["operator"])
            for site in item["best_sites"]:
                site["url"] = site_url(public_url, site["site_id"])
        return {**result, "note": NOTE, "grid_note": GRID_NOTE}
