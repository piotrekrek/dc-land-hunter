"""Audit a local PSE PDF against manually checked section 5 symbol lists.

Run python -m scripts.audit_planned_stations report.pdf --dedicated A1 A2 --other B1
with the actual symbols from both tables of that edition. Other projects stay separate.
No downloads, imports or score changes. Coordinates are estimates. Check all missing
symbols against project pages before deciding which are outside the search area.
"""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from dclh_pipeline.sources.pse import PLANNED_STATION_COORDS, _pdf_text, parse_planned_stations


def audit(text, dedicated, other, coords=PLANNED_STATION_COORDS):
    as_of, rows = parse_planned_stations(text)
    expected = [*dedicated, *other]
    if not dedicated or not other or len(set(expected)) != len(expected):
        raise ValueError("Check both lists for missing tables or duplicate symbols")
    parsed = [row[0] for row in rows]
    if len(set(parsed)) != len(parsed):
        raise ValueError("Duplicate parsed symbol")
    points = defaultdict(list)
    known = set()
    with coords.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            symbol = row["symbol"]
            lat, lon = float(row["lat"]), float(row["lon"])
            if symbol in known or not (48 < lat < 56 and 13 < lon < 25):
                raise ValueError(f"Check coordinates or duplicate symbol: {symbol}")
            known.add(symbol)
            if symbol in parsed and symbol in dedicated:
                points[lat, lon].append(symbol)
    return {
        "source_id": "pse_avail",
        "as_of": as_of.isoformat(),
        "coordinate_confidence": "estimated",
        "dedicated_count": len(dedicated),
        "not_parsed": sorted(set(dedicated) - set(parsed)),
        "unexpected_in_parser": sorted(set(parsed) - set(dedicated)),
        "no_coordinate_row": sorted(set(dedicated) - known),
        "mapped_dedicated_count": len(set(parsed) & set(dedicated) & known),
        "distinct_points": len(points),
        "shared_points": sorted(sorted(ids) for ids in points.values() if len(ids) > 1),
        "other_review_only": sorted(other),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--dedicated", required=True, nargs="+")
    parser.add_argument("--other", required=True, nargs="+")
    parser.add_argument("--coords", type=Path, default=PLANNED_STATION_COORDS)
    args = parser.parse_args()
    print(json.dumps(audit(_pdf_text(args.pdf), args.dedicated, args.other, args.coords), indent=2))
