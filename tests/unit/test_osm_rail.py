"""OSM railway lines and the distance to the nearest one (TAK 1.24) on a tiny generated PBF."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path

import osmium
import pytest
from osmium.osm.mutable import Node, Way
from shapely.geometry import box

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.features import SiteLayers, build_site_features, rail_line_km_fact
from dclh_pipeline.model.sites import Site
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.sources.osm_rail import rail_layer, read_rail
from dclh_pipeline.sources.prg import EPSG

LAT = 52.40  # near Poznań
M_PER_DEG_LON = 111_320 * math.cos(math.radians(LAT))
AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


def _lon(x_m: float) -> float:
    return 16.90 + x_m / M_PER_DEG_LON


def _write_pbf(path: Path, ways: list[tuple[dict[str, str], float]]) -> Path:
    """East-west ways 5 km long, each `dlat` degrees north of LAT, never sharing a node."""
    with osmium.SimpleWriter(str(path)) as w:
        for i, (tags, dlat) in enumerate(ways):
            a, b = 100 + 2 * i, 101 + 2 * i
            w.add_node(Node(id=a, location=(_lon(0.0), LAT + dlat)))
            w.add_node(Node(id=b, location=(_lon(5_000.0), LAT + dlat)))
            w.add_way(Way(id=i + 1, nodes=[a, b], tags=tags))
    return path


WAYS = [
    ({"railway": "rail", "usage": "main", "ref": "3"}, 0.00),  # the line
    ({"railway": "rail", "service": "siding"}, -0.01),  # a siding, ~1.1 km south: not a line
    ({"railway": "rail", "service": "yard"}, -0.005),
    ({"railway": "rail", "usage": "tourism"}, -0.02),
    ({"railway": "tram"}, -0.003),
    ({"railway": "abandoned"}, -0.004),
    ({"railway": "disused"}, -0.006),
    ({"railway": "narrow_gauge"}, -0.007),
    ({"railway": "rail", "usage": "industrial"}, 0.10),  # an industrial line without `service`: a line
]


@pytest.fixture
def rail(tmp_path: Path):  # type: ignore[no-untyped-def]
    return read_rail(_write_pbf(tmp_path / "mini.osm.pbf", WAYS))


def test_reads_only_lines_in_use(rail) -> None:  # type: ignore[no-untyped-def]
    assert len(rail) == 2
    assert rail.crs.to_epsg() == EPSG
    assert rail.length.iloc[0] == pytest.approx(5_000, rel=0.01)


def test_distance_is_to_the_nearest_line_not_to_a_siding(rail) -> None:  # type: ignore[no-untyped-def]
    layer = rail_layer(rail, AS_OF)
    assert layer is not None
    line = rail.iloc[0]
    x, y = line.interpolate(0.5, normalized=True).coords[0]
    # A 100 m square 2,300 m south of the line: sidings and trams nearer than that do not count.
    site = box(x - 50, y - 2_400, x + 50, y - 2_300)
    fact = rail_line_km_fact(site, layer)
    assert fact is not None
    assert fact.value == pytest.approx(2.3, abs=0.01)
    assert (fact.source_id, fact.as_of, fact.confidence) == ("osm_power", AS_OF, "estimated")
    crossed = box(x - 50, y - 50, x + 50, y + 50)
    assert rail_line_km_fact(crossed, layer).value == 0.0  # type: ignore[union-attr]


def test_no_lines_means_missing_never_zero(tmp_path: Path) -> None:
    empty = read_rail(_write_pbf(tmp_path / "none.osm.pbf", [({"railway": "tram"}, 0.0)]))
    assert empty.empty
    assert rail_layer(empty, AS_OF) is None
    assert rail_line_km_fact(box(0, 0, 10, 10), None) is None


def test_site_features_carry_the_distance_without_points(rail) -> None:  # type: ignore[no-untyped-def]
    x, y = rail.iloc[0].interpolate(0.5, normalized=True).coords[0]
    geom = box(x - 200, y - 1_700, x + 200, y - 1_200)
    site = Site("s1", None, ("p1",), geom, geom.area / 10_000, 0.8, 1.2, needs_split_suggestion=False)
    cfg = load_scoring()
    with_rail = build_site_features(site, SiteLayers(rail=rail_layer(rail, AS_OF)), cfg)
    without = build_site_features(site, SiteLayers(), cfg)
    assert with_rail.dist_rail_km is not None and with_rail.dist_rail_km.value == pytest.approx(1.2, abs=0.01)
    assert without.dist_rail_km is None
    # Context only: the distance moves neither the score nor completeness.
    a, b = score_site(with_rail, cfg), score_site(without, cfg)
    assert (a.score, a.upside_score, a.completeness) == (b.score, b.upside_score, b.completeness)
