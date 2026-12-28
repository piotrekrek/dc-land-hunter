"""Cardinality benchmark for the Compose API. Replicas preserve the three seed shapes and scores."""

import math
import os
import statistics
import time
from contextlib import ExitStack

import httpx
from sqlalchemy import text

from dclh_api import stations
from dclh_pipeline.db import session_scope
from tests.e2e.seed import CFG, seed

# Keep the original three records for card requests. Vary identifiers and translate polygons slightly.
# This deliberately measures dense, repeated station assignments, not national geographic coverage.
REPLICATE = """
INSERT INTO sites (
    site_id, powiat, zone_id, parcel_ids, area_ha, compactness, estimated_mw, score, upside_score,
    completeness, excluded, grid_badge, large_campus, split_suggested, flags, detail, scored_at, geom,
    profiles, verdict_built, verdict_container, kind, grid60, dist_node_km,
    node_osm_id, node_km, node2_osm_id, node2_km, verdict_pse100, built_up_confirmed
)
SELECT 'site-qa-' || i, powiat, zone_id, ARRAY['qa-' || i], area_ha, compactness, estimated_mw, score,
       upside_score, completeness, excluded, grid_badge, large_campus, split_suggested, flags, detail,
       scored_at, ST_Translate(geom, (i % 1000) * 0.1, (i / 1000) * 0.1),
       profiles, verdict_built, verdict_container, kind, grid60, dist_node_km,
       node_osm_id, node_km, node2_osm_id, node2_km, verdict_pse100, built_up_confirmed
FROM generate_series(1, :copies) AS g(i)
JOIN (SELECT *, row_number() OVER (ORDER BY area_ha) AS rn FROM sites) AS sample
ON sample.rn = 1 + ((i - 1) % 3)
"""


def load(size: int) -> str:
    seed()
    with session_scope() as session:
        site_id = session.scalar(text("SELECT site_id FROM sites WHERE area_ha = 32"))
        session.execute(text(REPLICATE), {"copies": size - 3})
        session.execute(text("ANALYZE sites"))
        if session.scalar(text("SELECT count(*) FROM sites")) != size or not site_id:
            raise RuntimeError("Unexpected benchmark data")
    return str(site_id)


def station_plan() -> None:
    rules = CFG.pse100
    with session_scope() as session:
        session.execute(text("SET LOCAL jit = off"))
        query = stations._STATIONS.format(in_range=stations._in_range("pse100"))
        plan = session.execute(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + query),
            stations._params(rules, rules.max_km, rules.min_mw),
        )
        print("\n### Station count plan\n\n```text")
        for line in plan.scalars():
            print(line)
        print("```")


def measure(client: httpx.Client, path: str, expected: int | str) -> tuple[float, float]:
    times = []
    for _ in range(21):
        start = time.perf_counter()
        response = client.get(path).raise_for_status()
        times.append(1000 * (time.perf_counter() - start))
        data = response.json()
        if isinstance(expected, str):
            if data["site_id"] != expected:
                raise RuntimeError("Wrong site card")
        elif data["total"] != expected or not data["items"]:
            raise RuntimeError(f"Unexpected result count for {path}: {data['total']} vs {expected}")
    samples = sorted(times[1:])
    return statistics.median(samples), samples[math.ceil(0.95 * len(samples)) - 1]


def main() -> None:
    size = int(os.environ["QA_ROWS"])
    if size not in (1000, 100000, 500000):
        raise ValueError("Unsupported dataset size")
    site = load(size)
    print(f"## Synthetic API benchmark ({size:,} sites)\n")
    print("Three repeated footprints, one warm-up, 20 sequential samples per endpoint. Times in ms.\n")
    print("| Endpoint | Median | p95 | Budget | Base p95 | Change | Result |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | --- |")
    with ExitStack() as stack:
        clients = {}
        hosts = ["api", "qa-reference"] if os.getenv("QA_COMPARE") == "1" else ["api"]
        credentials = {"email": "e2e-admin@example.org", "password": os.environ["E2E_PASSWORD"]}
        for host in hosts:
            url = f"http://{host}:8000/api/"
            clients[host] = stack.enter_context(httpx.Client(base_url=url, timeout=60, trust_env=False))
            clients[host].post("auth/login", json=credentials).raise_for_status()
        cases = [
            ("List", "sites", size - math.ceil(size / 3), 300),
            ("Filtered", "sites?min_ha=20", size // 3, 300),
            ("Card", f"sites/{site}", site, 500),
            ("Stations", "stations?max_km=25&min_mw=60", 1, 300),
        ]
        for label, path, expected, budget in cases:
            baseline = change = "n/a"
            reference = clients.get("qa-reference")
            if reference:
                _, previous = measure(reference, path, expected)
                baseline = f"{previous:.1f}"
            median, p95 = measure(clients["api"], path, expected)
            status = "review" if p95 > budget else "within budget"
            if reference:
                delta = p95 / previous - 1
                change = f"{delta:+.1%}"
                if delta > 0.20:
                    status = "review regression"
            print(f"| {label} | {median:.1f} | {p95:.1f} | {budget} | {baseline} | {change} | {status} |")
    station_plan()


if __name__ == "__main__":
    main()
