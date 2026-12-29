"""Offline screening of national manifests only. Run on a read-only copy of data/raw.

Use python -m scripts.audit_source_health /path/to/copy --as-of 2026-12-29.
No object reads, network, database or production writes. Dates are UTC. The cutoff is the
inspection date. Future entries are errors. An observed hash run is a lower bound on
unchanged bytes, never the source's effective date. Discarded attempts require job logs.
Regional and tile manifests cannot establish nationwide coverage and are excluded.
"""

import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

from dclh_pipeline.config import load_sources

# Read policy in layers.load_static_layers, grid_capacity and optional national connectors.
LATEST = ("prg", "osm_power", "gdos")
LAST_GOOD = (
    "ru_acts",
    "enea",
    "energa",
    "tauron",
    "pse_closed",
    "pse_odb",
    "pse_avail",
    "uke",
    "psi",
    "heat",
    "ure_osd",
)
# Screening thresholds based on declared cadence, not the actual scheduler.
DAYS = {"daily": 1, "weekly": 7, "monthly": 31}


def inspect_source(root: Path, source: str, today: date, cadence: str) -> dict:
    path = root / source / "manifest.jsonl"
    flags = []
    row = {"read_policy": "latest" if source in LATEST else "latest_good", "cadence": cadence, "flags": flags}
    if not path.exists():
        flags.append("missing_manifest")
        return row
    previous = last_good = same_since = digest = None
    latest_good = False
    try:
        with path.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                item = json.loads(line)
                stamp = datetime.fromisoformat(item["fetched_at"])
                latest_good = item.get("good", False)
                sha = item["sha256"]
                if (
                    item["source_id"] != source
                    or stamp.tzinfo is None
                    or not isinstance(latest_good, bool)
                    or not isinstance(sha, str)
                    or not sha
                ):
                    raise ValueError
                if stamp.astimezone(UTC).date() > today:
                    flags.append("future_fetch")
                    return row
                if previous is not None and stamp < previous:
                    flags.append("out_of_order")
                    return row
                previous = stamp
                if latest_good:
                    last_good = stamp.astimezone(UTC).date()
                    if digest != sha:
                        same_since, digest = last_good, sha
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        flags.append("invalid_manifest")
        return row
    if previous is not None and not latest_good:
        flags.append("unvalidated_latest")
    if last_good is None:
        flags.append("no_validated_fetch")
    else:
        age = (today - last_good).days
        row.update(last_good_fetch=str(last_good), age_days=age, same_good_bytes_since=str(same_since))
        if cadence in DAYS and age > DAYS[cadence]:
            flags.append("over_declared_interval")
    return row


def audit(root: Path, today: date) -> dict:
    config = load_sources()
    return {s: inspect_source(root, s, today, config.get(s).cadence) for s in LATEST + LAST_GOOD}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    print(json.dumps({"as_of_utc": str(args.as_of), "sources": audit(args.raw, args.as_of)}, indent=2))
