"""Scheduled refresh of the saved source snapshots (the `refresh_sources` job, infra/crontab).

A search reads the newest snapshot of a source. One that does not parse is therefore dropped from the manifest
again, so the nightly searches keep the last good one. `osm_power` also feeds the database (stations, lines,
the nearest PSE stations of each site, wind and PV per station), and `prg` the boundaries (`admin_units`),
each reloaded here in one transaction.

Stored sites keep the distances of their last search; the nightly rotation brings the new grid to them.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import geopandas as gpd
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.admin_units import load_admin_units
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.grid_load import load_grid
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.powiat_search import make_room
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.base import Source
from dclh_pipeline.sources.energa import EnergaConnector
from dclh_pipeline.sources.gdos import GdosConnector
from dclh_pipeline.sources.osm_power import OsmPowerConnector
from dclh_pipeline.sources.osm_res import read_res
from dclh_pipeline.sources.prg import PrgConnector
from dclh_pipeline.sources.tauron import TauronConnector
from dclh_pipeline.station_info import load_nodes, station_res, store_station_res
from dclh_pipeline.station_link import backfill_node_ids

log = logging.getLogger(__name__)

REFRESHABLE: dict[str, type[Source]] = {
    "prg": PrgConnector,
    "osm_power": OsmPowerConnector,
    "gdos": GdosConnector,
    "tauron": TauronConnector,
    "energa": EnergaConnector,
}
MIN_GRID_SHARE = (
    0.9  # a new extract with fewer stations or lines than this share of the stored ones is refused
)
MIN_UNITS_SHARE = 0.98  # a boundary file with fewer powiats or gminas than this share is refused
KEEP_OSM_EXTRACTS = 2  # each is about 2 GB, on the disk and in R2


def reload_grid(session: Session, table: gpd.GeoDataFrame, as_of: datetime) -> dict[str, int]:
    """Replace the stored stations and lines; raises (the caller rolls back) when it lost too much."""

    def counts() -> dict[str, int]:
        return {
            name: int(session.scalar(text(f"SELECT count(*) FROM {name}")) or 0)
            for name in ("substations", "lines")
        }

    before = counts()
    load_grid(session, table, as_of=as_of)
    after = counts()
    for name, old in before.items():
        if after[name] < MIN_GRID_SHARE * old:
            raise ValueError(f"the new extract has {after[name]} {name}, the stored grid {old}: not loaded")
    return after


def reload_units(session: Session, table: gpd.GeoDataFrame) -> dict[str, Any]:
    """Replace `admin_units`; raises when units are missing (the caller rolls back). Names changed powiats."""

    def codes() -> dict[str, set[str]]:
        rows = session.execute(text("SELECT level, teryt FROM admin_units")).all()
        return {level: {t for lv, t in rows if lv == level} for level in ("powiat", "gmina")}

    before = codes()
    load_admin_units(session, table)
    after = codes()
    for level, old in before.items():
        if len(after[level]) < MIN_UNITS_SHARE * len(old):
            raise ValueError(f"the new PRG has {len(after[level])} of {len(old)} {level} units: not loaded")
    return {
        "powiats_added": sorted(after["powiat"] - before["powiat"]),
        "powiats_removed": sorted(before["powiat"] - after["powiat"]),
    }


def refresh_source(source_id: str) -> dict[str, Any]:
    """Fetch and parse one source; the new snapshot stays only when it parses (and, for OSM, loads)."""
    settings, config = get_settings(), load_sources()
    connector = REFRESHABLE[source_id](config.get(source_id))
    store = SnapshotStore(settings.raw_dir)
    if source_id == "osm_power":
        make_room(settings)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=2,
    ) as client:
        snapshot = connector.fetch(client, store)
    summary: dict[str, Any] = {"new_content": snapshot.new_content}
    try:
        table = connector.parse(snapshot)
        summary["rows"] = len(table)
        if source_id == "prg":
            assert isinstance(table, gpd.GeoDataFrame)
            with session_scope() as session:
                summary |= reload_units(session, table)
        if source_id == "osm_power":
            assert isinstance(table, gpd.GeoDataFrame)
            radius = load_scoring().stations.res_km
            res_objects = read_res(snapshot.path)
            with session_scope() as session:
                summary |= reload_grid(session, table, snapshot.fetched_at)
                res = station_res(res_objects, load_nodes(session), radius)
                store_station_res(session, res, radius_km=radius, as_of=snapshot.fetched_at)
    except Exception:
        store.discard(snapshot)
        raise
    store.mark_good(snapshot)
    if source_id == "osm_power":
        summary["sites_relinked"] = backfill_node_ids(redo=True).linked
        summary["old_extracts_deleted"] = store.drop_old_objects(source_id, keep=KEEP_OSM_EXTRACTS)
    return summary


def refresh_sources(source_ids: Sequence[str]) -> dict[str, Any]:
    """Refresh each source on its own: one that fails is reported and does not stop the others.

    Raises when any failed, after all had their turn, so the job shows as failed in Zadania.
    """
    unknown = sorted(set(source_ids) - set(REFRESHABLE))
    if unknown or not source_ids:
        raise ValueError(
            f"refresh_sources needs 'sources' from {sorted(REFRESHABLE)}, got {unknown or 'none'}"
        )
    done: dict[str, Any] = {}
    failed: dict[str, str] = {}
    for source_id in source_ids:
        try:
            done[source_id] = refresh_source(source_id)
        except Exception as exc:
            log.exception("refresh of %s failed", source_id)
            failed[source_id] = f"{type(exc).__name__}: {exc}"
    if failed:
        raise RuntimeError(f"not refreshed (the last good data stays): {failed}; refreshed: {sorted(done)}")
    return done
