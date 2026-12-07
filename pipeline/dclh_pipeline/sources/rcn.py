"""RCN: the national register of real-estate prices and values (transactions), from the GUGiK WFS.

Feeds the land-price comparables on the site card (`comparables.py`); it has no effect on the score.

Verified from this machine on 12.11.2026 (docs/SOURCES.md): `https://mapy.geoportal.gov.pl/wss/service/rcn`,
WFS 2.0.0, open, no key. Feature type `ms:dzialki` is one polygon per parcel of a transaction (a transaction
with three parcels is three features sharing `TRAN_LOKALNY_ID_IIP`). The answer carries
`numberMatched="unknown"`, so the connector pages with `STARTINDEX` until a page comes back short.

Two traps, both checked against the live service:
  * **Axis order.** With `urn:ogc:def:crs:EPSG::2180` the service follows the EPSG axis order: northing first.
    The BBOX must be sent as `miny,minx,maxy,maxx` and every `posList` reads `northing easting`. A bbox sent
    the usual way silently returns another part of Poland (the first live test did). The connector swaps both
    and `parse` rejects points outside Poland.
  * **A bbox is not a powiat.** The answer includes neighbouring powiats; features are kept only when `TERYT`
    equals the requested powiat.

Units (checked 07.12.2026, docs/SOURCES.md): the service states no unit for `DZI_POW_EWID` or
`NIER_POW_GRUNTU` (plain `double`, no `uom`), and the unit differs by powiat: most send hectares (`0.1278`),
many send square metres (`1092`), a few mix both across years. Each parcel's unit is therefore read from its
own polygon: the reading closer to the polygon area wins, and a value that matches neither is unknown. The
deal's price is `TRAN_CENA_BRUTTO` (the whole transaction); `NIER_*` and `DZI_CENA_BRUTTO` cover one property
or parcel.

Personal data (brief 9.6): the notary's name (`DOK_TWORCA`), the deed number (`DOK_OZNACZENIE`,
`TRAN_OZNACZENIE_TRANS`) and the seller and buyer types are never read into the snapshot, not even in the
raw file on disk. Only the fields in `KEPT_FIELDS` are taken from each feature, and the polygon is reduced to
its centroid.
"""

from __future__ import annotations

import gzip
import json
import math
import re
from datetime import date
from typing import Any, ClassVar
from xml.etree import ElementTree as ET

import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

from dclh_pipeline.config import SourceSpec
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.base import Source
from dclh_pipeline.sources.egib import BBox
from dclh_pipeline.sources.prg import POLAND_BOUNDS

WFS_URL = "https://mapy.geoportal.gov.pl/wss/service/rcn"
EPSG = 2180
PAGE_SIZE = 1000
MAX_PAGES = 50  # per box; a fuller box (a big city) is split into quadrants
MAX_SPLIT_DEPTH = 6  # boxes down to ~500 m: central Warsaw and Gdańsk hold over 50 pages in a 2 km box
# XML 1.0 forbids these; the live service passes them through from free-text fields.
_ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_NS = {
    "wfs": "http://www.opengis.net/wfs/2.0",
    "gml": "http://www.opengis.net/gml/3.2",
    "ms": "http://mapserver.gis.umn.edu/mapserver",
}
# The only attributes read from a feature. Never add the notary, deed number or party fields.
KEPT_FIELDS: dict[str, str] = {
    "tx": "TRAN_LOKALNY_ID_IIP",
    "trans_type": "TRAN_RODZAJ_TRANS",
    "tx_price": "TRAN_CENA_BRUTTO",
    "nier_rodzaj": "NIER_RODZAJ",
    "share": "NIER_UDZIAL",
    "nier_area_raw": "NIER_POW_GRUNTU",  # m² or ha, see the module doc
    "nier_price": "NIER_CENA_BRUTTO",
    "parcel": "DZI_ID_DZIALKI",
    "parcel_area_raw": "DZI_POW_EWID",  # m² or ha, see the module doc
    "parcel_price": "DZI_CENA_BRUTTO",
    "land_use": "DZI_SPOSOB_UZYT",
    "mpzp": "DZI_PRZEZN_WMPZP",
}
FORBIDDEN_COLUMNS = frozenset(
    {"DOK_TWORCA", "DOK_OZNACZENIE", "TRAN_OZNACZENIE_TRANS", "TRAN_SPRZEDAJACY", "TRAN_KUPUJACY"}
)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
M2_PER_HA = 10_000.0
UNIT_TOLERANCE = 2.0  # a stated area may differ from the polygon area by up to this factor
INCOMPLETE_TOLERANCE = 1.05  # a property this much larger than the parcels we hold has parcels elsewhere
MIXED = "mieszane"


class RcnConnector(Source):
    id: ClassVar[str] = "rcn"

    def __init__(self, spec: SourceSpec, *, powiat: str, bbox: BBox, page_size: int = PAGE_SIZE) -> None:
        super().__init__(spec)
        self.powiat = powiat.zfill(4)
        x0, y0, x1, y1 = bbox
        self.bbox: BBox = (float(x0), float(y0), float(x1), float(y1))
        self.page_size = page_size

    def fetch(self, client: PoliteClient, store: SnapshotStore) -> Snapshot:
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        boxes: list[tuple[BBox, int]] = [(self.bbox, 0)]
        while boxes:
            box, depth = boxes.pop()
            batch = self._fetch_box(client, box)
            if batch is None:
                if depth >= MAX_SPLIT_DEPTH:
                    raise ValueError(f"RCN: more than {MAX_PAGES} pages in a box of powiat {self.powiat}")
                boxes.extend((quarter, depth + 1) for quarter in _quadrants(box))
                continue
            for record in batch:
                key = json.dumps(record, sort_keys=True)  # a parcel on a split line is in both boxes
                if key not in seen:
                    seen.add(key)
                    records.append(record)
        body = {"powiat": self.powiat, "bbox": self.bbox, "records": records}
        return store.save(
            self.id,
            json.dumps(body, ensure_ascii=False, sort_keys=True).encode(),
            suffix=".json",
            compress=True,  # about 10x smaller; 267 powiats took 3,3 GB plain (13.11.2026)
            url=WFS_URL,
            content_type="application/json",
        )

    def _fetch_box(self, client: PoliteClient, box: BBox) -> list[dict[str, Any]] | None:
        """This powiat's records in one box, or None when the box holds more than MAX_PAGES pages."""
        x0, y0, x1, y1 = box
        wfs_bbox = f"{y0},{x0},{y1},{x1},urn:ogc:def:crs:EPSG::{EPSG}"  # northing first, see the module doc
        records: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            resp = client.get(
                WFS_URL,
                params={
                    "SERVICE": "WFS",
                    "VERSION": "2.0.0",
                    "REQUEST": "GetFeature",
                    "TYPENAMES": "ms:dzialki",
                    "COUNT": self.page_size,
                    "STARTINDEX": page * self.page_size,
                    "BBOX": wfs_bbox,
                },
            )
            resp.raise_for_status()
            returned, batch = parse_page(resp.content)
            records.extend(r for r in batch if r["powiat"] == self.powiat)
            if returned < self.page_size:
                return records
        return None

    def parse(self, snapshot: Snapshot) -> gpd.GeoDataFrame:
        raw = snapshot.path.read_bytes()
        body = json.loads(gzip.decompress(raw) if snapshot.path.suffix == ".gz" else raw)
        return transactions_frame(body["records"])


def parse_page(xml: bytes) -> tuple[int, list[dict[str, Any]]]:
    """(features returned by the server, kept parcel records) of one GetFeature answer.

    Raises on a WFS exception report: an error page must not read as "no transactions".
    """
    text = _ILLEGAL_XML.sub("", xml.decode("utf-8", errors="replace"))
    root = ET.fromstring(text.encode())
    if root.tag.endswith("ExceptionReport"):
        raise ValueError(f"RCN returned an error: {xml[:300]!r}")
    returned = int(root.get("numberReturned") or 0)
    out: list[dict[str, Any]] = []
    for feature in root.iterfind("wfs:member/ms:dzialki", _NS):
        record = _record(feature)
        if record is not None:
            out.append(record)
    return returned, out


def _quadrants(box: BBox) -> list[BBox]:
    x0, y0, x1, y1 = box
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return [(x0, y0, mx, my), (mx, y0, x1, my), (x0, my, mx, y1), (mx, my, x1, y1)]


def _text(feature: ET.Element, name: str) -> str:
    el = feature.find(f"ms:{name}", _NS)
    return (el.text or "").strip() if el is not None else ""


def _record(feature: ET.Element) -> dict[str, Any] | None:
    date_el = feature.find("ms:DOK_DATA/gml:timePosition", _NS)
    version_el = feature.find("ms:TRAN_WERSJA_ID/gml:timePosition", _NS)
    tx_date = (date_el.text or "").strip() if date_el is not None else ""
    shape = _centroid(feature)
    tx = _text(feature, KEPT_FIELDS["tx"])
    if not tx or shape is None or not _DATE.match(tx_date):
        return None
    record: dict[str, Any] = {name: _text(feature, source) for name, source in KEPT_FIELDS.items()}
    record.update(
        powiat=_text(feature, "TERYT").zfill(4),
        tx_date=tx_date[:10],
        version=(version_el.text or "").strip() if version_el is not None else "",
        x=shape[0],
        y=shape[1],
        parcel_geom_m2=shape[2],
    )
    return record


def _centroid(feature: ET.Element) -> tuple[float, float, float] | None:
    """(easting, northing, area in m²) of the parcel polygon; `posList` is northing-first (module doc)."""
    polygons = []
    for poly in feature.iterfind(".//gml:Polygon", _NS):
        rings = []
        for pos in poly.iterfind(".//gml:posList", _NS):
            values = [float(v) for v in (pos.text or "").split()]
            rings.append([(values[i + 1], values[i]) for i in range(0, len(values) - 1, 2)])
        if rings and len(rings[0]) >= 4:
            polygons.append(Polygon(rings[0], rings[1:]))
    if not polygons:
        return None
    area = sum(p.area for p in polygons)
    if area <= 0:
        point = polygons[0].representative_point()
        return (point.x, point.y, 0.0)
    cx = sum(p.centroid.x * p.area for p in polygons) / area
    cy = sum(p.centroid.y * p.area for p in polygons) / area
    return (cx, cy, area)


def _number(value: str) -> float:
    try:
        return float(value.replace(",", "."))
    except ValueError:
        return 0.0


def unit_m2(value: float, geom_m2: float) -> float | None:
    """Square metres per unit of a stated area: 1 (m²) or 10 000 (ha), whichever matches the polygon.

    None when the area or the polygon is missing, or when neither reading is within UNIT_TOLERANCE of it.
    """
    if value <= 0 or geom_m2 <= 0:
        return None
    best = min((1.0, M2_PER_HA), key=lambda unit: abs(math.log(value * unit / geom_m2)))
    ratio = value * best / geom_m2
    return best if 1 / UNIT_TOLERANCE <= ratio <= UNIT_TOLERANCE else None


def _one(values: set[str]) -> str:
    """The single value, "" when none, MIXED when they differ."""
    return values.pop() if len(values) == 1 else ("" if not values else MIXED)


def _deal_area_m2(group: list[dict[str, Any]]) -> float:
    """Land area of the deal in m², or 0 when a parcel's unit is unknown or parcels are missing."""
    total = 0.0
    largest_property = 0.0
    for p in group:
        raw = _number(p["parcel_area_raw"])
        unit = unit_m2(raw, float(p.get("parcel_geom_m2") or 0.0))
        if unit is None:
            return 0.0
        total += raw * unit
        largest_property = max(largest_property, _number(p["nier_area_raw"]) * unit)
    # A property larger than the parcels we hold has parcels in another powiat: the price covers unseen land.
    return 0.0 if largest_property > total * INCOMPLETE_TOLERANCE else total


def _deal_price(group: list[dict[str, Any]]) -> float:
    """The whole transaction's price; else the parcels' prices summed, when every parcel has one."""
    price = _number(group[0].get("tx_price", ""))
    if price > 0:
        return price
    parcel_prices = [_number(p["parcel_price"]) for p in group]
    return sum(parcel_prices) if all(v > 0 for v in parcel_prices) else 0.0


def transactions_frame(records: list[dict[str, Any]]) -> gpd.GeoDataFrame:
    """One row per transaction from parcel records.

    A transaction on several parcels comes as several features. A repeated parcel keeps its newest version;
    the point is the area-weighted mean of the parcel centroids. Price is the transaction's; area is the sum
    of its parcels, each in the unit its polygon confirms (module doc). Either is 0 when it cannot be trusted,
    which keeps the row out of the comparables. Parcels that differ in use give `land_use = "mieszane"`;
    properties that differ in kind or share give "mieszane" there too.
    """
    rows: list[dict[str, Any]] = []
    by_tx: dict[str, dict[str, dict[str, Any]]] = {}
    for rec in records:
        parcels = by_tx.setdefault(rec["tx"], {})
        old = parcels.get(rec["parcel"])
        if old is None or rec["version"] >= old["version"]:
            parcels[rec["parcel"]] = rec
    for tx, parcels in by_tx.items():
        group = list(parcels.values())
        first = group[0]
        weights = [max(float(p.get("parcel_geom_m2") or 0.0), 1e-6) for p in group]
        total = sum(weights)
        rows.append(
            {
                "tx_id": tx,
                "powiat": first["powiat"],
                "tx_date": date.fromisoformat(first["tx_date"]),
                "price_zl": _deal_price(group),
                "area_ha": _deal_area_m2(group) / M2_PER_HA,
                "land_use": _one({p["land_use"] for p in group}),
                "mpzp": ";".join(sorted({p["mpzp"] for p in group if p["mpzp"]})),
                "nier_rodzaj": _one({p["nier_rodzaj"] for p in group}),
                "trans_type": first["trans_type"],
                "share": _one({p["share"] for p in group if p["share"]}),
                "parcels": len(group),
                "x": sum(p["x"] * w for p, w in zip(group, weights, strict=True)) / total,
                "y": sum(p["y"] * w for p, w in zip(group, weights, strict=True)) / total,
            }
        )
    frame = pd.DataFrame(rows, columns=list(TABLE_COLUMNS))
    table = gpd.GeoDataFrame(
        frame.drop(columns=["x", "y"]),
        geometry=gpd.points_from_xy(frame["x"], frame["y"]),
        crs=f"EPSG:{EPSG}",
    )
    _check_bounds(table)
    return table


TABLE_COLUMNS = (
    "tx_id",
    "powiat",
    "tx_date",
    "price_zl",
    "area_ha",
    "land_use",
    "mpzp",
    "nier_rodzaj",
    "trans_type",
    "share",
    "parcels",
    "x",
    "y",
)


def _check_bounds(table: gpd.GeoDataFrame) -> None:
    if table.empty:
        return
    minx, miny, maxx, maxy = table.total_bounds
    x0, y0, x1, y1 = POLAND_BOUNDS
    if minx < x0 or miny < y0 or maxx > x1 or maxy > y1:
        raise ValueError(
            f"RCN coordinates outside Poland ({minx:.0f},{miny:.0f} – {maxx:.0f},{maxy:.0f}); "
            "check the axis order (northing first in the WFS answer)"
        )
