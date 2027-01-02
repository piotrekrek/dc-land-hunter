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
    "Dwie niezależne linie to dwie niezależne stacje PSE 220/400 kV w zasięgu (decyzja 19.12.2026). "
    "Jedna stacja do rules.single_station_max_km daje najwyżej „Warunkowo” (decyzja 2.01.2027). "
    "Liczba linii 220/400 kV pochodzi z OpenStreetMap (szacunek, tylko informacja). "
    "Pole res to moc wiatrowa i PV (MW) w promieniu radius_km od stacji, z OpenStreetMap: szacunek, "
    "niezweryfikowany, tylko informacja (nie wpływa na kolejność). Pole notes to ręczna notatka właściciela. "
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
        profile: Annotated[
            stations.Profile, Field(description="Profile whose verdicts count (default: pse100)")
        ] = "pse100",
    ) -> dict[str, Any]:
        """PSE 220/400 kV stations worth checking for a 100 MW+ data centre ("które stacje PSE warto
        sprawdzić?"): stations with sites of `min_mw` or more within `max_km`, best first (number of green
        and yellow sites, then land still to verify, then the best site's score; rejected land never counts).
        Each row has `promising_sites`, `to_verify_ha`, `two_station_sites`/`two_station_ha` (rejected sites
        included), the sites by verdict, the lines count (OSM, an estimate, for information only), `res` (wind
        and PV MW nearby, OSM estimate), `notes` (the owner's hand note) and the best sites with `url`, second
        station and its distance."""

        def query(session: Any, _user: Any) -> dict[str, Any]:
            return stations.top_stations(
                session, max_km=max_km, min_mw=min_mw, profile=profile, limit=max(1, min(limit, MAX_LIMIT))
            )

        try:
            result = await run_db(query)
        except SQLAlchemyError as exc:
            raise ToolError("Baza danych jest niedostępna.") from exc
        for item in result["items"]:
            item["name"] = public_text(item["name"])
            item["operator"] = public_text(item["operator"])
            if item["notes"] is not None:  # the owner's free text
                for key in ("sections", "note", "source"):
                    item["notes"][key] = public_text(item["notes"][key])
            for site in item["best_sites"]:
                site["url"] = site_url(public_url, site["site_id"])
                site["second_station_name"] = public_text(site["second_station_name"])
        return {**result, "note": NOTE, "grid_note": GRID_NOTE}
