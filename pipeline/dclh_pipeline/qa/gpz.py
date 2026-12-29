"""The `gpz` report: how the operators' published MW were tied to stations, and what the sites hold.

The published lists are public, so unmatched station names are given; nothing about a site is.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from shapely import wkb
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.grid_capacity import GridCapacity
from dclh_pipeline.model.features import GpzCapacityItem, Substation
from dclh_pipeline.model.gpz_match import normalise_name
from dclh_pipeline.model.grid import StationClass, SubstationClass, derive_operator
from dclh_pipeline.qa.common import iso, share
from dclh_pipeline.qa.scan import SiteRow

MAX_UNMATCHED = 200
ACTIVE = "active standard sites"


def load_stations(session: Session) -> list[Substation]:
    """Stored stations (110 kV/SN, 220/400 kV or unreadable voltage), as a search sees them."""
    rows = session.execute(
        text(
            "SELECT osm_id, cls, voltages, ST_AsBinary(geom), name, operator, station_class FROM substations"
        )
    ).all()
    return [
        Substation(
            r[0],
            SubstationClass(r[1]),
            tuple(r[2] or ()),
            wkb.loads(bytes(r[3])),
            name=r[4],
            operator=r[5],
            station_class=StationClass(r[6]),
        )
        for r in rows
    ]


class GpzCounter:
    """What the active standard sites hold about published MW."""

    def __init__(self) -> None:
        self.active = 0
        self.with_mw: Counter[str] = Counter()
        self.zero: Counter[str] = Counter()
        self.match: Counter[str] = Counter()
        self.group = 0
        self.no_station = 0
        self.nearer = 0
        self.no_osm = 0

    def add(self, row: SiteRow) -> None:
        if row.kind != "standard" or row.excluded:
            return
        self.active += 1
        if row.mw is None:
            return
        self.with_mw[row.mw["source_id"]] += 1
        self.zero[row.mw["source_id"]] += row.mw["value"] == 0
        if row.gpz is None:
            self.no_station += 1
            return
        station = row.gpz["value"]
        self.match[station["match"]] += 1
        self.group += station["group"] is not None
        self.nearer += station["nearer"] is not None
        self.no_osm += station["osm_id"] is None

    def report(self) -> dict[str, Any]:
        held = self.with_mw.total()
        known = held - self.no_station
        return {
            "with_published_mw": share(held, self.active, ACTIVE),
            "without_published_mw": share(self.active - held, self.active, ACTIVE),
            "by_operator": {
                k: {**share(n, held, "sites with a published MW"), "real_zero_mw": self.zero[k]}
                for k, n in sorted(self.with_mw.items())
            },
            "station_not_stored_yet": share(self.no_station, held, "sites with a published MW"),
            "of_sites_with_a_stored_station": {
                "population": known,
                "by_match": dict(self.match.most_common()),
                "value_shared_by_a_group": share(self.group, known, "sites with a stored station"),
                "nearer_gpz_without_data": share(self.nearer, known, "sites with a stored station"),
                "no_osm_station": share(self.no_osm, known, "sites with a stored station"),
            },
        }


def _operator_row(
    dso: str, items: Sequence[GpzCapacityItem], listed: int, stations: dict[int, Substation]
) -> dict[str, Any]:
    linked = [(i, stations[i.osm_id]) for i in items if i.osm_id in stations and i.osm_id is not None]
    repeated = Counter(i.osm_id for i in items if i.osm_id is not None)
    of = f"rows of {dso}"
    return {
        "listed": listed,
        "used": share(len(items), listed, of),
        "by_match": dict(Counter(i.match for i in items).most_common()),
        "without_osm_station": share(sum(i.osm_id is None for i in items), listed, of),
        "no_value_or_conflicting": sum(i.mw is None for i in items),
        "real_zero_mw": sum(i.mw == 0 for i in items),
        "group_values": sum(i.group is not None for i in items),
        "stations_listed_more_than_once": sum(n > 1 for n in repeated.values()),
        "operator_differs_from_osm": sum(
            (op := derive_operator(s.operator)) is not None and op.value != dso for _, s in linked
        ),
        "name_differs_from_osm": sum(
            normalise_name(i.gpz_name) != normalise_name(s.name or "") for i, s in linked
        ),
        "station_class": dict(Counter(s.station_class.value for _, s in linked).most_common()),
        "station_kind": dict(Counter(s.cls.value for _, s in linked).most_common()),
        "newest_publication": iso(max((i.as_of for i in items if i.as_of), default=None)),
    }


def gpz_data(capacity: GridCapacity, stations: Sequence[Substation], sites: GpzCounter) -> dict[str, Any]:
    results = [r for r in capacity.results if r.dso in ("enea", "energa", "tauron")]
    items = capacity.capacity.items if capacity.capacity else ()
    by_id = {s.osm_id: s for s in stations}
    operators = {}
    for dso in ("enea", "energa", "tauron", "pge"):
        listed = sum(r.dso == dso for r in results)
        if not listed:
            why = "publishes nothing for loads" if dso == "pge" else "no list imported"
            operators[dso] = {"listed": None, "reason": why}
            continue
        row = _operator_row(dso, [i for i in items if i.source_id == dso], listed, by_id)
        operators[dso] = row
    lost = [r for r in results if r.method == "none"]
    eligible = [
        s
        for s in stations
        if s.cls is SubstationClass.GPZ_110_SN
        and s.station_class in (StationClass.OPERATOR_GPZ, StationClass.UNKNOWN)
    ]
    covered = capacity.capacity.covered if capacity.capacity else frozenset()
    return {
        "operators": operators,
        "ambiguous_names": sum(r.reason.startswith("niejednoznaczne") for r in lost),
        "unmatched": share(len(lost), len(results), "published rows"),
        "unmatched_rows": [
            {"operator": r.dso, "listed_name": r.dso_gpz_name, "best_similarity": round(r.score)}
            for r in lost
        ][:MAX_UNMATCHED],
        "eligible_stations_with_data": share(
            sum(s.osm_id in covered for s in eligible), len(eligible), "110 kV/SN stations in Poland"
        ),
        "sites": sites.report(),
    }
