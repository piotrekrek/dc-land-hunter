"""Write a compact GitHub job summary from local pytest or Vitest output."""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def summarize(junit: Path, coverage: Path | None = None) -> None:
    cases = ET.parse(junit).findall(".//testcase")
    counts: Counter[str] = Counter()
    gaps = []
    for case in cases:
        skipped = case.find("skipped")
        if skipped is not None:
            status = "xfail" if skipped.get("type") == "pytest.xfail" else "skipped"
            gaps.append((status, case.get("classname", ""), case.get("name", "")))
        elif case.find("failure") is not None or case.find("error") is not None:
            status = "failed"
        else:
            status = "passed"
        counts[status] += 1

    print("## Test results")
    print("| Passed | Failed or errored | Skipped | Expected failures |")
    print("| ---: | ---: | ---: | ---: |")
    print(f"| {counts['passed']} | {counts['failed']} | {counts['skipped']} | {counts['xfail']} |")
    if gaps:
        print("\n### Skips and expected failures (first 20)")
        for status, suite, name in gaps[:20]:
            label = " ".join(f"{suite}.{name}".replace("`", "'").split())[:180]
            print(f"- {status} `{label}`")

    if coverage is None:
        return
    if not coverage.is_file():
        print("\nPython coverage unavailable.")
        return
    files = json.loads(coverage.read_text(encoding="utf-8"))["files"]
    print("\n### Python statement coverage")
    print("| Package | Covered | Statements | Coverage |")
    print("| --- | ---: | ---: | ---: |")
    for package in ("pipeline/dclh_pipeline", "api/dclh_api", "pipeline/dclh_pipeline/scoring"):
        rows = [data["summary"] for path, data in files.items() if path.startswith(package + "/")]
        total = sum(row["num_statements"] for row in rows)
        covered = sum(row["covered_lines"] for row in rows)
        ratio = f"{covered / total:.1%}" if total else "n/a"
        print(f"| `{package}` | {covered} | {total} | {ratio} |")


if __name__ == "__main__":
    summarize(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
