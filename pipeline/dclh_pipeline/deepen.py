"""Level 2 of the search funnel: ask KIUG (soil) and KIMPZP (zoning points) about stored sites (PLAN.md, F2).

The `deepen` job takes `{"site_ids": [...]}` (sites asked for on demand), `{"powiat": "0201"}` or
`{"all": true}` (the qualifying sites of a powiat or of the whole AOI, `qualifying_site_ids`, highest score
first), plus an optional `not_after` (ISO time, the end of the night window) and `limit`. It runs the samplers
of a search (same code, same per-host throttle, both hosts at once) in chunks of sites, and after each chunk
patches the stored features of those sites, rescores and reprofiles them in place (UPDATE in `site_id` order,
one small transaction a chunk) and writes `site_history` for changed verdicts.
Per service `detail.level2` keeps the last outcome, when it was asked and when it last answered. A site that
got an answer has `detail.depth = 2`; `detail.deepened_at` moves only when no request about it failed. A
service that failed is asked again after a few days, on its own. The powiat is not searched again, so no
area layers are loaded: only the two facts change, the rest of a site's features stay as stored.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from shapely import wkb
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline import built_up
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.layers import soil_sampler, zoning_sampler
from dclh_pipeline.model.features import ZoningLayer
from dclh_pipeline.model.sites import Site
from dclh_pipeline.powiat_search import SEARCH_CACHE_TTL, make_room, not_after_of
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.response_cache import ResponseCache
from dclh_pipeline.scoring import history
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.level2 import (
    DEPTH,
    KIMPZP,
    KIUG,
    LAYERS,
    RETRY,
    RETRY_AFTER,
    STALE_SQL,
    Outcome,
    due_layers,
    kimpzp_zoning,
    updated_record,
    with_level2,
)
from dclh_pipeline.scoring.rating import (
    SET_SCORE,
    SET_VERDICTS,
    RatingRules,
    score_columns,
    to_jsonable,
    verdict_columns,
    with_outside_aoi,
)
from dclh_pipeline.scoring.types import Fact
from dclh_pipeline.search import SamplingAbortedError, SearchDeadlineError, _sample_concurrently
from dclh_pipeline.settings import Settings, get_settings
from dclh_pipeline.snapshots import SnapshotStore

log = logging.getLogger(__name__)

# Sites per sampling round: about 5 requests a site on the slower host (KIUG, 1 per second) is 4-5 minutes.
CHUNK = 50
MAX_CONSECUTIVE_FAILURES = 2  # chunks that fail in a row before the job gives up
KIUG_ERROR_SHARE = 0.5  # a chunk where more of the KIUG points than this got no answer is a failure, not data


@dataclass(frozen=True)
class Level2Sample:
    """What KIUG and KIMPZP answered for one chunk of sites."""

    soil: dict[str, Fact[float]]
    zoning: ZoningLayer | None
    kiug_answers: dict[str, int] = field(default_factory=dict)
    kimpzp_answers: dict[str, int] = field(default_factory=dict)
    seconds: dict[str, float] = field(default_factory=dict)
    outcomes: dict[str, dict[str, Outcome]] = field(default_factory=dict)  # per service, per site asked about


Sampler = Callable[[list[Site], list[Site]], Level2Sample]  # the sites to ask KIUG about, and KIMPZP


@dataclass
class DeepenReport:
    requested: int = 0
    deepened: int = 0
    changed: int = 0  # sites whose score or a verdict moved
    skipped_locked: int = 0  # rows another transaction held: left for the next run
    stopped_before: str | None = None  # why the job ended early (the night window closed)
    chunks_failed: int = 0
    kiug_answers: dict[str, int] = field(default_factory=dict)
    kimpzp_answers: dict[str, int] = field(default_factory=dict)
    outcomes: dict[str, dict[str, int]] = field(default_factory=dict)  # per service: sites by outcome
    step_seconds: dict[str, float] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        return {
            "requested": self.requested,
            "deepened": self.deepened,
            "changed": self.changed,
            "skipped_locked": self.skipped_locked,
            "remaining": self.requested - self.deepened - self.skipped_locked,
            "stopped_before": self.stopped_before,
            "chunks_failed": self.chunks_failed,
            "kiug_answers": self.kiug_answers,
            "kimpzp_answers": self.kimpzp_answers,
            "outcomes": self.outcomes,
            "step_seconds": {k: round(v, 1) for k, v in self.step_seconds.items()},
        }


def _add(into: dict[str, Any], more: dict[str, Any]) -> None:
    for key, value in more.items():
        into[key] = into.get(key, 0) + value


# --- which sites -------------------------------------------

_QUALIFYING = text(
    f"""
    SELECT s.site_id FROM sites s
    WHERE NOT s.excluded
      AND (s.kind = 'standard' OR s.grid60 = 'strong')   -- the small plots a search samples
      AND (CAST(:powiat AS text) IS NULL OR s.powiat = :powiat)
      AND {STALE_SQL}
      AND (
        (s.score >= :min_score
         AND (s.verdict_built IS DISTINCT FROM 'red' OR s.verdict_container IS DISTINCT FROM 'red'
              OR COALESCE(s.verdict_pse100, 'red') <> 'red'))
        OR EXISTS (SELECT 1 FROM watches w WHERE w.site_id = s.site_id)
        OR EXISTS (SELECT 1 FROM project_cards p WHERE p.site_id = s.site_id AND p.stage <> 'rejected')
      )
    ORDER BY s.score DESC, s.site_id
    LIMIT :limit
    """
)


def _limits(now: datetime | None) -> tuple[datetime, datetime]:
    """(fresh, retry): answers older than the first, and failures older than the second, are asked again."""
    now = now or datetime.now(UTC)
    return now - timedelta(days=load_scoring().funnel.max_age_days), now - RETRY_AFTER


def qualifying_site_ids(
    session: Session, *, powiat: str | None = None, limit: int = 100_000, now: datetime | None = None
) -> list[str]:
    """Sites of the funnel's level 2, most valuable (highest score) first.

    Not excluded, not red in every profile, `score >= funnel.min_score`; watched and pipeline sites whatever
    their score. A site deepened (or sampled by a search) within `funnel.max_age_days` is skipped, unless a
    service failed on it (`due_layers`). A site that has no level-2 facts yet is the common case: it has no
    `deepened_at` and no KIUG fact, so it never counts as fresh.
    """
    funnel = load_scoring().funnel
    fresh, retry = _limits(now)
    return list(
        session.scalars(
            _QUALIFYING,
            {"powiat": powiat, "fresh": fresh, "retry": retry, "min_score": funnel.min_score, "limit": limit},
        )
    )


def fresh_site_ids(session: Session, site_ids: Sequence[str], *, now: datetime | None = None) -> set[str]:
    """Of `site_ids`, those with nothing due (`due_layers`): an on-demand request adds nothing."""
    fresh, retry = _limits(now)
    return set(
        session.scalars(
            text(f"SELECT site_id FROM sites s WHERE site_id = ANY(:ids) AND NOT {STALE_SQL}"),
            {"ids": list(site_ids), "fresh": fresh, "retry": retry},
        )
    )


# --- sampling ----------------------------------------------


@contextmanager
def network_sampler(settings: Settings, not_after: datetime | None) -> Iterator[Sampler]:
    """The KIMPZP and KIUG samplers of a search on one client, as one `Sampler` (both at the same time)."""
    config, cfg = load_sources(), load_scoring()
    store = SnapshotStore(settings.raw_dir)
    failed = threading.Event()

    def stop() -> None:
        if failed.is_set():
            raise SamplingAbortedError("the other sampler failed")
        if not_after is not None and datetime.now(UTC) >= not_after:
            raise SearchDeadlineError("KIMPZP and KIUG sampling")

    cache = ResponseCache(settings.data_dir / "http-cache", SEARCH_CACHE_TTL)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=2,
        cache=cache,
    ) as client:

        def sample(soil_sites: list[Site], plan_sites: list[Site]) -> Level2Sample:
            seconds: dict[str, float] = {}
            outcomes: dict[str, dict[str, Outcome]] = {KIUG: {}, KIMPZP: {}}
            sample_zoning = zoning_sampler(client, config, store, stop, outcomes[KIMPZP])
            sample_soil = soil_sampler(client, config, store, cfg, stop, outcomes[KIUG])
            failed.clear()
            zoning, soil = _sample_concurrently(
                (lambda: sample_zoning(plan_sites)) if plan_sites else None,
                (lambda: sample_soil(soil_sites)) if soil_sites else None,
                seconds,
                failed.set,
            )
            facts, kiug_answers = soil if soil is not None else ({}, {})
            layer, kimpzp_answers = zoning if zoning is not None else (None, {})
            return Level2Sample(facts, layer, kiug_answers, kimpzp_answers, seconds, outcomes)

        yield sample


def _check_health(sample: Level2Sample) -> None:
    """Refuse a chunk whose KIUG points mostly got no answer: marking its sites would hide an outage."""
    total = sum(sample.kiug_answers.values())
    errors = sample.kiug_answers.get("error", 0)
    if total and errors / total > KIUG_ERROR_SHARE:
        raise RuntimeError(f"KIUG gave no answer for {errors} of {total} points")


# --- writing -----------------------------------------------

_LOAD_SITES = text(
    """
    SELECT site_id, zone_id, parcel_ids, ST_AsBinary(geom) AS geom, area_ha, compactness, estimated_mw,
           detail -> 'level2' AS record, detail ->> 'depth' AS depth, detail ->> 'deepened_at' AS deepened_at,
           detail -> 'features' -> 'soil_class_iii_pct' AS soil
    FROM sites WHERE site_id = ANY(:ids) ORDER BY site_id
    """
)
_LOCK_SITES = text(
    """
    SELECT site_id, powiat, kind, area_ha, estimated_mw, ST_AsBinary(geom) AS geom,
           detail -> 'features' AS features, detail -> 'score' AS stored_score, score, verdict_built,
           verdict_container, verdict_pse100, parcel_ids[1] AS parcel_id, node_km, node2_km,
           detail -> 'level2' AS record, COALESCE(CAST(detail ->> 'depth' AS int), 1) AS depth,
           detail ->> 'deepened_at' AS deepened_at
    FROM sites WHERE site_id = ANY(:ids) ORDER BY site_id FOR UPDATE SKIP LOCKED
    """
)
_UPDATE = text(
    f"""
    UPDATE sites SET {SET_SCORE}, {SET_VERDICTS},
        detail = jsonb_set(jsonb_set(detail,
                    '{{score}}', CAST(:score_json AS jsonb)),
                    '{{features}}', CAST(:features_json AS jsonb)) || CAST(:stamp AS jsonb)
    WHERE site_id = :site_id
    """
)


def read_sites(session: Session, site_ids: Sequence[str]) -> dict[str, list[Site]]:
    """The sites to ask each service about, as `Site` objects (the samplers need the id and geometry).

    Only the services that are due; a site named by hand with nothing due is asked about at both.
    """
    fresh, retry = _limits(None)
    out: dict[str, list[Site]] = {layer: [] for layer in LAYERS}
    for r in session.execute(_LOAD_SITES, {"ids": list(site_ids)}):
        site = Site(
            r.site_id,
            r.zone_id,
            tuple(r.parcel_ids),
            wkb.loads(bytes(r.geom)),
            r.area_ha,
            r.compactness,
            r.estimated_mw,
            False,
        )
        stored = {"depth": r.depth, "deepened_at": r.deepened_at, "features": {"soil_class_iii_pct": r.soil}}
        if r.record is not None:
            stored["level2"] = r.record
        for layer in due_layers(stored, fresh, retry) or LAYERS:
            out[layer].append(site)
    return out


def _stamp(row: Any, sample: Level2Sample, now: datetime) -> dict[str, Any]:
    """`depth`, `deepened_at` and `level2` of a site after `sample`; an error alone moves `level2` only."""
    asked = {layer: sites[row.site_id] for layer, sites in sample.outcomes.items() if row.site_id in sites}
    stamp: dict[str, Any] = {"level2": updated_record(row.record, asked, now)}
    if any(o is not Outcome.ERROR for o in asked.values()):
        stamp["depth"] = DEPTH
    if asked and not any(one["outcome"] in RETRY for one in stamp["level2"].values()):
        stamp["deepened_at"] = now.isoformat()
    return stamp


def apply_sample(
    session: Session,
    sample: Level2Sample,
    site_ids: Sequence[str],
    now: datetime,
    rating: RatingRules | None = None,
) -> tuple[int, int, int]:
    """Patch, rescore and write the sites of one chunk. Returns (written, changed, skipped_locked).

    The rows are read again here with `FOR UPDATE SKIP LOCKED` in `site_id` order, so a search that replaced
    a site meanwhile is respected (a site whose row is gone is skipped) and two writers never wait for each
    other. Runs inside the caller's transaction.
    """
    rating = rating or RatingRules.load()
    rows = session.execute(_LOCK_SITES, {"ids": list(site_ids)}).all()
    updates: list[dict[str, Any]] = []
    history_rows: list[dict[str, Any]] = []
    changed = 0
    for r in rows:
        shape = wkb.loads(bytes(r.geom))
        rules = rating.of(r.kind, shape)
        features = with_level2(
            features_from_detail(r.features),
            soil=sample.soil.get(r.site_id),
            zoning=kimpzp_zoning(shape, sample.zoning),
        )
        sc = with_outside_aoi(score_site(features, rules.scoring), r.stored_score)
        verdicts = rating.verdicts(
            features,
            sc.exclusions,
            rules,
            parcel_id=r.parcel_id,
            node_km=r.node_km,
            node2_km=r.node2_km,
        )
        new = built_up.hold_columns(
            score_columns(sc) | verdict_columns(verdicts), built_up.held_at(r.stored_score)
        )
        updates.append(
            {
                "site_id": r.site_id,
                **new,
                "features_json": json.dumps(to_jsonable(features), ensure_ascii=False),
                "stamp": json.dumps(_stamp(r, sample, now)),
            }
        )
        history_rows.append(
            {
                **new,
                "site_id": r.site_id,
                "powiat": r.powiat,
                "kind": r.kind,
                "area_ha": r.area_ha,
                "estimated_mw": sc.estimated_mw if sc.estimated_mw is not None else r.estimated_mw,
            }
        )
        changed += abs(r.score - new["score"]) >= 0.05 or any(
            getattr(r, v) != new[v] for v in history.VERDICTS
        )
    history.record_changes(session, history_rows, scored_at=now)  # before the rows change
    if updates:
        session.execute(_UPDATE, updates)
    return len(updates), changed, len(site_ids) - len(rows)


# --- the job -----------------------------------------------


def run_deepen(
    payload: dict[str, Any], *, sampler: Sampler | None = None, settings: Settings | None = None
) -> dict[str, Any]:
    """Run one `deepen` job. `sampler` replaces the network samplers (tests)."""
    not_after = not_after_of(payload)
    with session_scope() as session:
        if payload.get("site_ids"):
            site_ids = [str(s) for s in payload["site_ids"]]
        elif payload.get("powiat") or payload.get("all"):
            powiat = str(payload["powiat"]) if payload.get("powiat") else None
            site_ids = qualifying_site_ids(session, powiat=powiat, limit=int(payload.get("limit", 100_000)))
        else:
            raise ValueError("deepen needs 'site_ids', 'powiat' or 'all'")
    report = DeepenReport(requested=len(site_ids))
    if not site_ids:
        return report.summary()
    if sampler is None:
        settings = settings or get_settings()
        if settings.contact_email.endswith(".invalid"):
            raise ValueError("set DCLH_CONTACT_EMAIL first (it goes into the User-Agent)")
        make_room(settings)
        with network_sampler(settings, not_after) as network:
            _run_chunks(site_ids, network, not_after, report)
    else:
        _run_chunks(site_ids, sampler, not_after, report)
    return report.summary()


def _run_chunks(
    site_ids: list[str], sampler: Sampler, not_after: datetime | None, report: DeepenReport
) -> None:
    failures = 0
    rating = RatingRules.load()
    for start in range(0, len(site_ids), CHUNK):
        chunk = site_ids[start : start + CHUNK]
        if not_after is not None and datetime.now(UTC) >= not_after:
            report.stopped_before = "the night window closed"
            return
        try:
            with session_scope() as session:
                due = read_sites(session, chunk)
            began = time.monotonic()
            sample = sampler(due[KIUG], due[KIMPZP])
            _check_health(sample)
            report.step_seconds["sampling"] = (
                report.step_seconds.get("sampling", 0.0) + time.monotonic() - began
            )
            for name, sec in sample.seconds.items():
                report.step_seconds[name] = report.step_seconds.get(name, 0.0) + sec
        except SearchDeadlineError as exc:
            report.stopped_before = f"the night window closed ({exc.step})"
            return
        except Exception as exc:
            if isinstance(exc, OSError) and exc.errno == 28:  # ENOSPC: the host's problem, not the chunk's
                raise
            failures += 1
            report.chunks_failed += 1
            log.warning("deepen: a chunk of %s sites failed: %s", len(chunk), exc)
            if failures >= MAX_CONSECUTIVE_FAILURES:
                raise RuntimeError(f"deepen stopped after {failures} failed chunks: {exc}") from exc
            continue
        failures = 0
        with session_scope() as session:
            written, changed, locked = apply_sample(session, sample, chunk, datetime.now(UTC), rating)
        report.deepened += written
        report.changed += changed
        report.skipped_locked += locked
        _add(report.kiug_answers, sample.kiug_answers)
        _add(report.kimpzp_answers, sample.kimpzp_answers)
        for layer, sites in sample.outcomes.items():
            _add(report.outcomes.setdefault(layer, {}), Counter(o.value for o in sites.values()))
