"""Offline profile comparison. Reads a scratch snapshot in a read-only transaction."""

import argparse
import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import geopandas as gpd
from shapely import from_wkb, union_all
from sqlalchemy import text

from dclh_pipeline.config import load_profiles, load_scoring
from dclh_pipeline.db import session_scope
from dclh_pipeline.model.features import GeomIndex, Layer, constraint_facts
from dclh_pipeline.profiles import features_from_detail, penalty_flags, profile_verdict
from dclh_pipeline.scoring.engine import net_area_ha, ramp_down, score_site
from dclh_pipeline.scoring.rating import RatingRules, small_site_config, stored_stations, with_outside_aoi

WEIGHTS = dict(energy=45, zoning=20, land=15, connectivity=10, road=5, bonus=5)
COMMERCIAL = dict(price_vs_market=25, energy_readiness=25, time_to_ready=20, assembly=15, uplift=15)
LAYERS = ("protected_nature", "flood_10_or_1", "forest", "mining_area")
NET_KEYS = {"forest_pct_over", "mining_area_active", "flood_10_or_1_pct"}
COLORS = ("green", "yellow", "manual", "red")


def measure(site, f, layers, minimum):
    """Use only matching snapshots. A percentage alone cannot locate a cut through the site."""
    shares = {name: getattr(f, name + "_pct") for name in LAYERS}
    if (
        not site.is_valid
        or site.area <= 0
        or not f.area_ha
        or abs(site.area / 10000 - f.area_ha.value) > 0.01
    ):
        return None, None, "geometry"
    if any(v is None or v.confidence == "missing" for v in shares.values()):
        return None, None, "layers"
    if any(x.value for x in shares.values()):
        if not all(name in layers for name in shares):
            return None, None, "remeasure"
        measured = constraint_facts(site, layers)
        cuts = []
        for name, fact in shares.items():
            current = measured[name + "_pct"]
            if (
                abs(current.value - fact.value) > 0.00001
                or current.source_id != fact.source_id
                or current.as_of != fact.as_of
            ):
                return None, None, "snapshot_conflict"
            if name != "forest" or fact.value * f.area_ha.value / 100 >= minimum:
                cuts.extend(layers[name].index.intersecting(site))
        site = site.difference(union_all(cuts))
    largest = max((g.area for g in getattr(site, "geoms", [site])), default=0)
    return site.area / 10000, largest / 10000, None


def fresh(stamp, today):
    return stamp is not None and 0 <= (today - stamp).days <= 365


def evidence(row, f, name, today, review):
    pse = name == "pse100"
    operator = row["node_km"] is not None if pse else f.dist_gpz110_operator_km is not None
    level = (
        2 if operator else int(not pse and (f.dist_gpz110_km is not None or f.dist_line110_km is not None))
    )
    head = None if pse else f.published_gpz_headroom_mw
    if operator and (head or review.get("development_verified") is True):
        level = 3
    expiry = row["conditions_expiry"]
    issued = row["document_date"]
    documented = row["level"] in ("agreement_signed", "conditions_issued")
    if (
        documented
        and issued
        and issued <= today
        and expiry
        and expiry >= today
        and row["attached"]
        and review.get("scope_verified") is True
    ):
        return 5
    if review.get("analysis_verified") is True:
        return 4
    return level


def commercial(review):
    values = [review.get(key) for key in COMMERCIAL]
    if any(v is not None and (type(v) not in (int, float) or not 0 <= v <= 100) for v in values):
        raise ValueError("Commercial inputs must be 0..100")
    if None in values:
        return None
    return round(sum(review[k] * w for k, w in COMMERCIAL.items()) / 100, 2)


def technical(parts, penalty, weights=WEIGHTS):
    return round(max(0, min(100, sum(parts[k] * v for k, v in weights.items()) - penalty)), 2)


def assess(row, rules, name, today, layers, review):
    geom = from_wkb(bytes(row["geom"]))
    local = rules.of(row["kind"], geom)
    spec = local.profiles.profiles[name]
    f = features_from_detail(row["features"] or {})
    if review and (
        not review.get("source_id")
        or review.get("profile") != name
        or not review.get("as_of")
        or not fresh(date.fromisoformat(review["as_of"]), today)
    ):
        review = {}
    original = f
    head = f.published_gpz_headroom_mw
    if head and (not head.as_of or not fresh(head.as_of.date(), today) or head.confidence == "missing"):
        f = replace(f, published_gpz_headroom_mw=None)
    net, largest, issue = measure(geom, f, layers, local.profiles.hard.forest_min_ha)
    sc = with_outside_aoi(score_site(f, local.scoring, usable_ha=net), row["stored"])
    stations = stored_stations(rules.scoring.pse100, row["node_km"], row["node2_km"])
    verdict = profile_verdict(
        f, name, local.profiles, penalty_flags(sc.exclusions), stations, usable_ha=net, shadow_grid=True
    )
    level = evidence(row, f, name, today, review)
    gaps = [c.key for c in verdict.to_check if c.blocking]
    # Gaps that say nothing about the site: the heritage register has no feed, PGE publishes no load capacity,
    # and a powiat last searched before 12.11.2026 has no station operator until its next search.
    # They are listed and cost points or confidence, but never decide the colour.
    unknown = []
    if issue:
        gaps.append(issue)
    if largest is not None and largest < spec.min_area_ha:
        gaps.append("fragmented")
    if level < 5:
        gaps.append("power_scope")
    if name != "pse100":
        if f.published_gpz_headroom_mw is None:
            unknown.append("headroom_stale" if head else "headroom")
        if level < 5 and f.dist_gpz110_operator_km is None:
            unknown.append("operator")
    for key in ("zoning", "built_up_pct", "on_heritage_register", "dist_public_road_m", "residential_min_m"):
        fact = getattr(f, key)
        if not fact or fact.value == "unknown" or fact.confidence == "missing":
            (unknown if key == "on_heritage_register" else gaps).append(key)
    recent_mw = f.published_gpz_headroom_mw  # None when the publication is stale
    if review.get("conflict") is True or (
        level == 5 and recent_mw and recent_mw.value <= 0 and name != "pse100"
    ):
        gaps.append("conflict")
    blockers = [b.key for b in verdict.blockers]
    excluded = [e.key for e in sc.exclusions if e.mode == "exclude"]
    old = {e["key"] for e in (row["stored"] or {}).get("exclusions", []) if e["mode"] == "exclude"}
    hold = (
        row["built_up_confirmed"]
        or row["rejected"]
        or (row["excluded"] and (not old or bool(old - NET_KEYS)))
    )
    if issue:
        excluded = [k for k in excluded if k not in NET_KEYS]
        blockers = [k for k in blockers if k not in ("flood", "forest", "mining")]
    color = str(verdict.category)
    if net is not None and net < spec.min_area_ha:
        blockers.append("net_area")
    if hold or excluded or blockers:
        color = "red"
    elif issue or "fragmented" in gaps or "conflict" in gaps:
        color = "manual"
    elif gaps and color == "green":
        color = "yellow"
    cats = {c.category: c.points / c.max_points if c.max_points else 0 for c in sc.categories}
    parts = {k: cats[k] for k in ("zoning", "land", "connectivity", "bonus")}
    parts["land"] *= min(1, largest / spec.min_area_ha) if largest is not None else 0
    road = f.dist_public_road_m
    parts["road"] = ramp_down(road.value, 25, 300) if road else 0
    if name == "pse100":
        proximity = (
            ramp_down(row["node_km"], spec.pse_km.full, spec.pse_km.zero) if row["node_km"] is not None else 0
        )
        parts["energy"] = 0.4 * proximity + 0.6 * level / 5
    else:
        gpz = f.dist_gpz110_operator_km
        head = f.published_gpz_headroom_mw
        capacity = max(0, min(1, head.value / spec.headroom_mw.full)) if head and level >= 3 and gpz else 0
        proximity = ramp_down(gpz.value, spec.gpz110_km.full, spec.gpz110_km.zero) if gpz else 0
        parts["energy"] = 0.2 * proximity + 0.4 * capacity + 0.4 * level / 5
    penalty = sum(e.penalty_points for e in sc.exclusions if e.mode == "penalty") - sum(
        i.points for i in sc.items if i.category == "penalty"
    )
    known = [i for i in sc.items if i.confidence != "missing" and i.max_points > 0]
    reliability = sum(i.confidence == "verified" for i in known) / max(1, len(known))
    recent = sum(bool(i.as_of and fresh(i.as_of.date(), today)) for i in known) / max(1, len(known))
    confidence = (
        40 * sc.completeness
        + 20 * reliability
        + 20 * recent
        + 20 * (level >= 4)
        - 25 * ("conflict" in gaps or issue == "snapshot_conflict")
    )
    action = "Sprawdź dokumentację i dojazd"
    if gaps:
        action = "Zweryfikuj dane krytyczne"
    if "power_scope" in gaps:
        action = "Potwierdź moc i termin u operatora"
    if "conflict" in gaps:
        action = "Wyjaśnij sprzeczne dane"
    if issue or "fragmented" in gaps:
        action = "Sprawdź geometrię wyłączeń"
    if color == "red":
        action = "Odrzuć lub sprawdź blokadę"
    sampled = row["sampled"]
    baseline = row["verdict_" + name]
    return dict(
        site_id=row["site_id"],
        kind=row["kind"],
        grid60=row["grid60"],
        profile=name,
        v1=row["score"] or 0,
        v1_color=baseline,
        listed=row["kind"] == "standard"
        and (row["estimated_mw"] or 0) >= 60
        and not row["excluded"]
        and baseline in ("yellow", "green"),
        profile_score=verdict.score,
        color=color,
        technical=technical(parts, penalty),
        parts=parts,
        penalty=penalty,
        investment=commercial(review),
        confidence=round(max(0, confidence), 1),
        power=f"E{level}",
        evidence_level=row["level"],
        document_date=str(row["document_date"]) if row["document_date"] else None,
        expiry=str(row["conditions_expiry"]) if row["conditions_expiry"] else None,
        critical=gaps,
        unknown=unknown,
        blocked=excluded + blockers,
        hold=bool(hold),
        action=action,
        net_ha=net,
        largest_ha=largest,
        conservative_ha=net_area_ha(f),
        upside=sc.upside_score - sc.score,
        priority=row["priority"],
        excluded=row["excluded"],
        stale=not sampled or (today - sampled.date()).days > rules.scoring.funnel.max_age_days,
        review_source=review.get("source_id"),
        review_date=review.get("as_of"),
        facts={
            k: [v.source_id, v.as_of.isoformat() if v.as_of else None, v.confidence]
            for k, v in vars(original).items()
            if v is not None
        },
    )


QUERY = text("""
SELECT s.site_id,s.kind,s.grid60,s.estimated_mw,s.score,s.excluded,s.built_up_confirmed,
    s.verdict_built,s.verdict_container,s.verdict_pse100,s.node_km,s.node2_km,
    ST_AsBinary(s.geom) AS geom,s.detail->'features' AS features,s.detail->'score' AS stored,
    CAST(COALESCE(s.detail->>'deepened_at',s.detail->'features'->'soil_class_iii_pct'->>'as_of')
         AS timestamptz) AS sampled,
    EXISTS(SELECT 1 FROM project_cards p WHERE p.site_id=s.site_id AND p.stage='rejected') AS rejected,
    (EXISTS(SELECT 1 FROM watches w WHERE w.site_id=s.site_id) OR
     EXISTS(SELECT 1 FROM project_cards p WHERE p.site_id=s.site_id AND p.stage<>'rejected')) AS priority,
    e.level,e.document_date,e.conditions_expiry, NULLIF(trim(e.attachment_url),'') IS NOT NULL AS attached
FROM sites s LEFT JOIN power_evidence e ON e.site_id=s.site_id
WHERE s.powiat=:powiat AND (s.kind='standard' OR :small) AND ST_SRID(s.geom)=2180
ORDER BY s.site_id
""")


def snapshot(powiat, name, today, layers, reviews):
    cfg = load_scoring()
    rules = RatingRules(cfg, small_site_config(cfg), load_profiles())
    with session_scope() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        rows = session.execute(QUERY, dict(powiat=powiat, small=name == "container")).mappings()
        return [assess(r, rules, name, today, layers, reviews.get(r["site_id"], {})) for r in rows]


def rank(rows, weights=WEIGHTS):
    def key(r):
        score = technical(r["parts"], r["penalty"], weights)
        return (COLORS.index(r["color"]), -(r["profile_score"] + score), -r["confidence"], r["site_id"])

    return sorted(rows, key=key)


def read_layers(path):
    layers = {}
    for key, meta in json.loads(path.read_text()).items():
        if key not in LAYERS:
            raise ValueError(key)
        frame = gpd.read_file(path.parent / meta["file"], layer=key)
        if frame.crs is None or frame.crs.to_epsg() != 2180 or not frame.geometry.is_valid.all():
            raise ValueError("Invalid spatial snapshot")
        stamp = datetime.fromisoformat(meta["as_of"]) if meta.get("as_of") else None
        layers[key] = Layer(meta["source_id"], GeomIndex(frame.geometry), stamp)
    return layers


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("powiat")
    parser.add_argument("profile", choices=["built", "container", "pse100"])
    parser.add_argument("--layers", type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    today = datetime.now(UTC).date()
    rows = snapshot(
        args.powiat,
        args.profile,
        today,
        read_layers(args.layers) if args.layers else {},
        json.loads(args.reviews.read_text()) if args.reviews else {},
    )
    print(
        json.dumps(
            dict(
                as_of=str(today),
                profile=args.profile,
                powiat=args.powiat,
                weights=WEIGHTS,
                standard=rank([r for r in rows if r["kind"] == "standard"]),
                small=rank([r for r in rows if r["kind"] == "small"]),
            ),
            ensure_ascii=False,
            allow_nan=False,
        )
    )
