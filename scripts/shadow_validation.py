"""Plan enrichment and blind review, then evaluate a frozen shadow snapshot offline."""

import argparse
import hashlib
import json
from pathlib import Path

from scripts.shadow_score import WEIGHTS, rank


def shuffle(ids, seed):
    return sorted(ids, key=lambda i: hashlib.sha256(f"{seed}/{i}".encode()).digest())


def plan(rows, n, seed):
    if n < 0:
        raise ValueError("Negative budget")
    pool = {
        r["site_id"]: r
        for r in rows
        if r["stale"] and not r["excluded"] and not r["hold"] and r["color"] != "red"
    }
    chosen = {}

    def take(ids, count, key):
        for i in ids:
            if count <= 0 or len(chosen) >= n:
                break
            if i in pool and i not in chosen:
                chosen[i] = key
                count -= 1

    best = sorted(pool, key=lambda i: (-pool[i]["v1"], i))
    take([i for i in best if pool[i]["priority"]], n, "priority")
    left = n - len(chosen)
    take([i for i in best if pool[i]["v1"] >= 50], round(left * 0.6), "score")
    low = shuffle([i for i in best if pool[i]["v1"] < 50], seed)
    take(low, round(left * 0.1), "explore")
    take(
        sorted([i for i in best if pool[i]["upside"] > 0], key=lambda i: -pool[i]["upside"]),
        round(left * 0.3),
        "upside",
    )
    take(best, n, "fill")
    return chosen


def shortlist(rows, weights):
    return [r["site_id"] for r in rank(rows, weights) if r["color"] in ("green", "yellow") and not r["hold"]]


def tune(training, labels):
    pool = [
        r for r in training if r["site_id"] in labels and not r["hold"] and r["color"] in ("green", "yellow")
    ]
    if len(pool) < 100 or min(sum(labels[r["site_id"]] == y for r in pool) for y in (True, False)) < 15:
        raise ValueError("Need 100 eligible training labels with at least 15 per class")
    candidates = [WEIGHTS]
    for a in WEIGHTS:
        for b in WEIGHTS:
            if a != b and WEIGHTS[b] > 5:
                candidates.append(WEIGHTS | {a: WEIGHTS[a] + 5, b: WEIGHTS[b] - 5})

    def quality(weights):
        ids = shortlist(pool, weights)
        return sum(labels[i] for i in ids[:30]), sum(labels[i] for i in ids[:10])

    return max(candidates, key=quality)


def validate(rows, known, labels, seed, weights=WEIGHTS):
    data = {r["site_id"]: r for r in rows}
    if len(data) != len(rows) or not set(known) <= data.keys() or not labels.keys() <= data.keys():
        raise ValueError("Duplicate sites or unmatched IDs")
    base = sorted([i for i in data if data[i]["listed"]], key=lambda i: (-data[i]["v1"], i))
    new = shortlist(rows, WEIGHTS)
    tuned = shortlist(rows, weights)
    groups = {}
    used = set()
    deficits = {}

    def group(key, ids, n):
        group_ids = [i for i in ids if i not in used][:n]
        groups[key] = group_ids
        used.update(group_ids)
        deficits[key] = n - len(group_ids)

    group("top", base, 30)
    group("known", shuffle(set(known), seed), 15)
    remaining = shuffle(data, seed)
    rejected = [i for i in remaining if data[i]["excluded"] or data[i]["v1_color"] == "red"]
    group("rejected", rejected, 15)
    set_rejected = set(rejected)
    candidates = [i for i in remaining if i not in set_rejected and not data[i]["hold"]]
    group("mid", [i for i in candidates if 50 <= data[i]["v1"] <= 70], 20)
    group("low", [i for i in candidates if data[i]["v1"] < 50], 20)
    used.update(base[:30] + new[:30] + tuned[:30])

    def fraction(ids, n):
        return sum(labels[i] for i in ids) / n if len(ids) == n and all(i in labels for i in ids) else None

    def precision(ids):
        return {str(k): fraction(ids[:k], k) for k in (10, 30)}

    gaps = [i for i, r in data.items() if r["color"] == "green" and r["critical"]]
    missed = fraction(groups["rejected"], 15)
    shadow_rejected = shuffle([i for i in data if data[i]["color"] == "red" and not data[i]["hold"]], seed)[
        :15
    ]
    used.update(shadow_rejected)
    shadow_missed = fraction(shadow_rejected, 15)
    metrics = precision(new)
    complete = not any(deficits.values()) and used <= labels.keys()
    return dict(
        groups=groups,
        deficits=deficits,
        missing=len(used - labels.keys()),
        green_gaps=gaps,
        v1=precision(base),
        v2=metrics,
        candidate=precision(tuned),
        weights=weights,
        rejected_positive_share=missed,
        v2_rejected_positive_share=shadow_missed,
        v2_rejected_sample=shadow_rejected,
        known_in_shortlist=len(set(groups["known"]) & set(new)),
        meets_targets=complete
        and not gaps
        and (metrics["10"] or 0) >= 0.8
        and (metrics["30"] or 0) >= 0.7
        and shadow_missed is not None
        and shadow_missed < 0.1,
        blind=dict.fromkeys(shuffle(used, seed)),
    )


def read(path):
    return json.loads(path.read_text())


def decisions(path):
    values = read(path) if path else {}
    if any(v is not None and type(v) is not bool for v in values.values()):
        raise ValueError("Use JSON true, false or null")
    return {i: v for i, v in values.items() if v is not None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--also", type=Path, action="append", default=[])
    parser.add_argument("--known", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--training", type=Path)
    parser.add_argument("--train-labels", type=Path)
    parser.add_argument("--seed", default="pilot-1")
    parser.add_argument("--budget", type=int, default=100)
    parser.add_argument("--blind", action="store_true")
    args = parser.parse_args()
    snap = read(args.snapshot)
    for path in args.also:
        other = read(path)
        if any(other[key] != snap[key] for key in ("profile", "as_of", "weights")):
            parser.error("Use matching dates, profiles and weights")
        for kind in ("standard", "small"):
            snap[kind].extend(other[kind])
    rows = snap["standard"]
    weights = WEIGHTS
    if bool(args.training) != bool(args.train_labels):
        parser.error("Provide training and train-labels together")
    if args.training:
        old = read(args.training)
        if old["profile"] != snap["profile"] or {r["site_id"] for r in rows} & {
            r["site_id"] for r in old["standard"]
        }:
            parser.error("Need independent training sites for the same profile")
        weights = tune(old["standard"], decisions(args.train_labels))
    result = validate(
        rows, read(args.known) if args.known else [], decisions(args.labels), args.seed, weights
    )
    if args.blind:
        print(json.dumps(result["blind"], indent=2))
    else:
        result.pop("blind")
        result["enrichment"] = plan(rows + snap["small"], args.budget, args.seed)
        print(json.dumps(result, indent=2))
