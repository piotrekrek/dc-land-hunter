"""Import RCN land transactions of one powiat into `land_transactions` (CLI `dclh import-rcn` and the job).

A repeated import replaces the powiat's rows: they are deleted and inserted again in one transaction, so a
transaction the parser now rejects does not linger with old figures. Apartments are skipped (not land).
Before anything is written, the powiat's agricultural median must be plausible (`check_agricultural_median`).
The powiat's bounding box comes from `admin_units` (EPSG:2180).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import geopandas as gpd
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline import comparables as cmp
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.rcn import RcnConnector

log = logging.getLogger(__name__)

_UPSERT = text(
    """
    INSERT INTO land_transactions (tx_id, powiat, tx_date, price_zl, area_ha, land_use, mpzp, nier_rodzaj,
                                   trans_type, share, parcels, geom, imported_at)
    VALUES (:tx_id, :powiat, :tx_date, :price_zl, :area_ha, :land_use, :mpzp, :nier_rodzaj,
            :trans_type, :share, :parcels, ST_SetSRID(ST_MakePoint(:x, :y), 2180), now())
    ON CONFLICT (tx_id) DO UPDATE SET
        powiat = EXCLUDED.powiat, tx_date = EXCLUDED.tx_date, price_zl = EXCLUDED.price_zl,
        area_ha = EXCLUDED.area_ha, land_use = EXCLUDED.land_use, mpzp = EXCLUDED.mpzp,
        nier_rodzaj = EXCLUDED.nier_rodzaj, trans_type = EXCLUDED.trans_type, share = EXCLUDED.share,
        parcels = EXCLUDED.parcels, geom = EXCLUDED.geom, imported_at = EXCLUDED.imported_at
    """
)
_DELETE = text("DELETE FROM land_transactions WHERE powiat = :powiat")
_BBOX = text(
    """
    SELECT ST_XMin(geom) AS x0, ST_YMin(geom) AS y0, ST_XMax(geom) AS x1, ST_YMax(geom) AS y1
    FROM admin_units WHERE level = 'powiat' AND teryt = :teryt
    """
)


def powiat_bbox(session: Session, powiat: str) -> tuple[float, float, float, float]:
    row = session.execute(_BBOX, {"teryt": powiat.zfill(4)}).mappings().first()
    if row is None:
        raise ValueError(f"no powiat {powiat!r} in admin_units; run `dclh load-admin` first")
    return (float(row["x0"]), float(row["y0"]), float(row["x1"]), float(row["y1"]))


def land_rows(table: gpd.GeoDataFrame) -> list[dict[str, Any]]:
    """Rows to upsert: land only, with the point split into x and y."""
    land = table[table["nier_rodzaj"].str.startswith("nieruchomoscGruntowa")]
    rows: list[dict[str, Any]] = []
    for rec in land.itertuples(index=False):
        rows.append(
            {
                "tx_id": rec.tx_id,
                "powiat": rec.powiat,
                "tx_date": rec.tx_date,
                "price_zl": rec.price_zl,
                "area_ha": rec.area_ha,
                "land_use": rec.land_use,
                "mpzp": rec.mpzp,
                "nier_rodzaj": rec.nier_rodzaj,
                "trans_type": rec.trans_type,
                "share": rec.share,
                "parcels": int(rec.parcels),
                "x": rec.geometry.x,
                "y": rec.geometry.y,
            }
        )
    return rows


def transactions(rows: list[dict[str, Any]]) -> list[cmp.Transaction]:
    return [
        cmp.Transaction(
            tx_date=r["tx_date"],
            price_zl=r["price_zl"],
            area_ha=r["area_ha"],
            land_use=r["land_use"],
            nier_rodzaj=r["nier_rodzaj"],
            trans_type=r["trans_type"],
            share=r["share"],
            powiat=r["powiat"],
            x=r["x"],
            y=r["y"],
        )
        for r in rows
    ]


def import_powiat(session: Session, powiat: str) -> dict[str, Any]:
    """Download and upsert one powiat. Returns a summary for `runs.summary` and the CLI."""
    settings = get_settings()
    if settings.contact_email.endswith(".invalid"):
        raise ValueError("set DCLH_CONTACT_EMAIL first (it goes into the User-Agent)")
    config = load_sources()
    bbox = powiat_bbox(session, powiat)
    connector = RcnConnector(config.get("rcn"), powiat=powiat, bbox=bbox)
    store = SnapshotStore(settings.raw_dir)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=2,
    ) as client:
        snapshot = connector.fetch(client, store)
    table = connector.parse(snapshot)
    rows = land_rows(table)
    median = cmp.check_agricultural_median(
        transactions(rows),
        today=datetime.now(UTC).date(),
        label=f"powiat {connector.powiat}",
        cfg=load_scoring().rcn,
    )
    store.mark_good(snapshot)
    session.execute(_DELETE, {"powiat": connector.powiat})
    if rows:
        session.execute(_UPSERT, rows)
    return {
        "powiat": connector.powiat,
        "transactions": len(table),
        "land_rows": len(rows),
        "comparable": sum(1 for t in transactions(rows) if cmp.is_comparable(t)),
        "agricultural_median_zl_m2": None if median is None else round(median, 2),
    }
