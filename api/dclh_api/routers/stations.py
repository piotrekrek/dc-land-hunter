"""`GET /api/stations`: the station-first view of the "PSE 100+" beta mode (PLAN.md E2)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from dclh_api import stations
from dclh_api.deps import db_session
from dclh_api.security import current_user
from dclh_pipeline.config import Pse100

router = APIRouter(tags=["stations"], dependencies=[Depends(current_user)])


class StationSite(BaseModel):
    site_id: str
    score: float
    area_ha: float
    estimated_mw: float
    verdict: str | None
    dist_km: float
    two_stations: bool  # a second independent PSE station lies within max_km
    second_station_id: int | None
    second_station_name: str | None
    second_station_km: float | None
    second_station_lat: float | None
    second_station_lon: float | None
    qualifying: bool  # not rejected by the profile (verdict other than red)
    gmina: str | None  # null when admin_units has no match
    lat: float
    lon: float


class Verdicts(BaseModel):
    green: int
    yellow: int
    red: int
    manual: int


class StationRes(BaseModel):
    """Wind and PV MW within `radius_km` of the station, from OSM (an estimate, information only)."""

    wind_mw: float
    solar_mw: float
    wind_objects: int
    solar_objects: int
    radius_km: float
    source_id: str
    as_of: str | None
    confidence: str
    verified: bool


class StationNote(BaseModel):
    """The owner's hand note on a station (`data/manual/pse_stations_notes.csv`)."""

    modernised_year: int | None
    sections: str | None
    note: str | None
    date: str | None
    source: str | None


class StationRow(BaseModel):
    station_id: int  # OSM id
    name: str | None
    operator: str | None
    voivodeship: str | None
    voltages_kv: list[int]
    lat: float
    lon: float
    lines: int  # 220/400 kV lines ending at the station (OSM, estimate: information only)
    circuits: int
    lines_confidence: str
    capacity_note: str
    res: StationRes | None  # None until `dclh backfill-station-res` has run
    notes: StationNote | None
    sites: int
    verdicts: Verdicts
    two_station_sites: int  # sites of this station with a second independent station in range
    two_station_ha: float
    promising_sites: int  # green and yellow
    to_verify_ha: float  # land of the "manual" sites
    qualifying_sites: int
    qualifying_ha: float
    nearest_km: float | None
    best_score: float | None
    best_sites: list[StationSite]


class StationsPage(BaseModel):
    rules: Pse100
    profile: str
    total: int
    items: list[StationRow]


class StationSitesPage(BaseModel):
    station_id: int
    total: int
    items: list[StationSite]


MaxKm = Annotated[float | None, Query(gt=0, le=200, description="Default: `pse100.max_km`")]
MinMw = Annotated[float | None, Query(ge=0, description="Default: `pse100.min_mw`")]


@router.get("/stations", response_model=StationsPage)
def list_stations(
    session: Annotated[Session, Depends(db_session)],
    max_km: MaxKm = None,
    min_mw: MinMw = None,
    profile: stations.Profile = "pse100",
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
) -> dict[str, Any]:
    try:
        return stations.top_stations(session, max_km=max_km, min_mw=min_mw, profile=profile, limit=limit)
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Baza danych jest niedostępna.") from exc


@router.get("/stations/{station_id}/sites", response_model=StationSitesPage)
def station_sites(
    station_id: int,
    session: Annotated[Session, Depends(db_session)],
    max_km: MaxKm = None,
    min_mw: MinMw = None,
    profile: stations.Profile = "pse100",
    group: Annotated[
        stations.VerdictGroup | None,
        Query(description="Only these verdicts, best first; without it all sites, nearest first"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    try:
        return stations.station_sites(
            session,
            station_id,
            max_km=max_km,
            min_mw=min_mw,
            profile=profile,
            group=group,
            limit=limit,
            offset=offset,
        )
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Baza danych jest niedostępna.") from exc
