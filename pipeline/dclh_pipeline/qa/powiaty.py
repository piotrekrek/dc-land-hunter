"""The `powiaty` report: which powiats were searched, how completely, and what is still missing in each."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.job_outcome import error_code, job_outcome
from dclh_pipeline.powiat_search import AOI_MIN_SHARE, RU_PARTIAL_NOTE
from dclh_pipeline.qa.common import iso, share
from dclh_pipeline.qa.scan import LAYERS, PowiatSites

_UNITS = text(
    """
    SELECT p.teryt, p.name, CASE WHEN EXISTS (SELECT 1 FROM aoi) THEN COALESCE(
             (SELECT sum(ST_Area(ST_Intersection(p.geom, a.geom))) FROM aoi a
              WHERE ST_Intersects(p.geom, a.geom)), 0) / NULLIF(ST_Area(p.geom), 0) END AS in_aoi
    FROM admin_units p WHERE p.level = 'powiat' ORDER BY p.teryt
    """
)
_RUNS = text("SELECT teryt, last_attempt_at, last_ok_at, status, error, sites, seconds FROM search_runs")
_JOBS = text(
    """
    SELECT powiat, kind, status, finished_at, summary, error FROM qa_jobs
    WHERE kind = 'search' AND powiat IS NOT NULL AND status IN ('done', 'failed') ORDER BY finished_at, id
    """
)
_DEEPENED = text(
    """
    SELECT powiat, max(detail->>'deepened_at') FROM sites
    WHERE kind = 'standard' AND NOT excluded GROUP BY powiat
    """
)
FUNNEL = (
    "parcels_fetched",
    "parcels_in_seed",
    "parcels_below_min",
    "clusters",
    "clusters_below_min_area",
    "scored",
    "excluded",
    "small_candidates",
    "small_kept",
)


def _state(attempt: Any, searched: bool) -> str:
    """`never` was not tried; `failed_never_ok` was tried and has no data; the rest hold a full search."""
    if not searched:
        return "failed_never_ok" if attempt is not None else "never"
    if attempt.status != "ok":
        return "ok_then_failed"
    return "ok_plans_incomplete" if (attempt.error or "").startswith(RU_PARTIAL_NOTE) else "ok"


def _search_counts(jobs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    outcomes = [job_outcome(j["kind"], j["status"], j["summary"], j["error"]) for j in jobs]
    kinds = Counter(o.outcome for o in outcomes)
    return {
        "attempts": len(outcomes) - kinds["skipped"],
        "full": kinds["completed"],
        "partial": kinds["partial"],
        "failed": kinds["failed"],
        "skipped": kinds["skipped"],
        "skip_reasons": dict(Counter(o.reason_code for o in outcomes if o.outcome == "skipped")),
        "failure_codes": dict(Counter(o.reason_code for o in outcomes if o.outcome == "failed")),
    }


def _last_search(jobs: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The funnel of the newest search that saved sites. A number no run recorded is null, not zero."""
    for job in reversed(jobs):
        did = job_outcome(job["kind"], job["status"], job["summary"], job["error"])
        if did.outcome not in ("completed", "partial") or not job["summary"]:
            continue
        found, ru = job["summary"], job["summary"].get("ru") or {}
        return {
            "finished_at": iso(job["finished_at"]),
            "outcome": did.outcome,
            "found_no_site": found.get("sites") == 0,
            # A parcel tile that fails twice fails the whole search, so a finished one has them all.
            "parcel_tiles": {"expected": found.get("tiles"), "fetched": found.get("tiles")},
            "plan_tiles": {"fetched": ru.get("tiles_fetched"), "skipped": ru.get("tiles_skipped")},
            **{k: found.get(k) for k in FUNNEL},
        }
    return None


def powiaty_data(
    session: Session, sites: Mapping[str, PowiatSites], old: dict[str, Any] | None
) -> dict[str, Any]:
    runs = {r.teryt: r for r in session.execute(_RUNS)}
    jobs: defaultdict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for job in session.execute(_JOBS).mappings():
        jobs[str(job["powiat"])].append(dict(job))
    deepened = {str(p): at for p, at in session.execute(_DEEPENED) if p}
    rows = []
    for unit in session.execute(_UNITS):
        if unit.in_aoi is not None and unit.in_aoi < AOI_MIN_SHARE:
            continue
        run, counted = runs.get(unit.teryt), sites.get(unit.teryt, PowiatSites())
        mine = jobs.get(unit.teryt, [])
        of = "active standard sites of the powiat"
        rows.append(
            {
                "teryt": unit.teryt,
                "name": unit.name,
                "area_in_aoi_pct": None if unit.in_aoi is None else round(100 * float(unit.in_aoi), 1),
                "state": _state(run, run is not None and run.last_ok_at is not None),
                "last_attempt_at": iso(run.last_attempt_at) if run else None,
                "last_full_success_at": iso(run.last_ok_at) if run else None,
                "last_deepened_at": deepened.get(unit.teryt),
                "last_failure_code": error_code(run.error or "") if run and run.status != "ok" else None,
                "searches": _search_counts(mine),
                "last_search": _last_search(mine),
                "sites": {
                    "active": counted.active,
                    "excluded": counted.excluded,
                    "small_active": counted.small_active,
                    "small_excluded": counted.small_excluded,
                    "by_depth": {str(k): n for k, n in sorted(counted.by_depth.items())},
                },
                "layers_pct": {
                    layer: share(counted.known[layer], counted.active, of)["pct"] for layer in LAYERS
                },
                "missing_items": dict(counted.missing_items.most_common()),
            }
        )
    states = Counter(r["state"] for r in rows)
    return {
        "powiats": len(rows),
        "rule": f"powiats with at least {AOI_MIN_SHARE:.0%} of their area in the search area",
        "by_state": {k: share(n, len(rows), "powiats of the search area") for k, n in sorted(states.items())},
        "never_searched": [r["teryt"] for r in rows if r["state"] == "never"],
        "layers_pct_denominator": "active standard sites of the powiat; null when it has none",
        "newly_searched_since_previous": None
        if old is None
        else sorted(
            {r["teryt"] for r in rows if r["last_full_success_at"]}
            - {r["teryt"] for r in old["data"]["rows"] if r["last_full_success_at"]}
        ),
        "rows": rows,
    }
