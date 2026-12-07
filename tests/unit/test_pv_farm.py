"""Large PV farm fact (B5.1) and the expert's power checklist (C3): plant relations, the fact, the RTB lines."""

from __future__ import annotations

import math
from pathlib import Path

import osmium
import pytest
from osmium.osm.mutable import Node, Relation, Way
from shapely.geometry import Point

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.features import SiteLayers, build_site_features
from dclh_pipeline.model.sites import Site
from dclh_pipeline.rtb import POWER_CHECKLIST_PL, PowerEvidence, propose_rag
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.sources.osm_res import (
    RELATION_ID_OFFSET,
    SOLAR_MW_PER_HA,
    pv_farm_layer,
    read_res,
    res_clusters,
)

LAT = 52.40
M_PER_DEG_LAT = 111_320.0
M_PER_DEG_LON = M_PER_DEG_LAT * math.cos(math.radians(LAT))
SOLAR_PLANT = {"power": "plant", "plant:source": "solar", "type": "multipolygon"}


def _loc(x_m: float, y_m: float) -> tuple[float, float]:
    return (16.90 + x_m / M_PER_DEG_LON, LAT + y_m / M_PER_DEG_LAT)


def _write_pbf(path: Path) -> Path:
    """Three solar plant multipolygons 30 km apart, plus a closed-way plant and a panel field (PBF order)."""
    nodes: list[Node] = []
    ways: list[Way] = []
    relations: list[Relation] = []
    next_id = [0]

    def new_id() -> int:
        next_id[0] += 1
        return next_id[0]

    def ring(x: float, y: float, side: float) -> list[int]:
        ids = []
        for dx, dy in ((0, 0), (side, 0), (side, side), (0, side)):
            nid = new_id()
            nodes.append(Node(id=nid, location=_loc(x + dx, y + dy)))
            ids.append(nid)
        return [*ids, ids[0]]

    def way(refs: list[int], tags: dict[str, str] | None = None) -> int:
        wid = new_id()
        ways.append(Way(id=wid, nodes=refs, tags=tags or {}))
        return wid

    # A: tagged 65 MW, its outer ring split over two untagged ways, with an inner ring (a hole).
    outer = ring(0.0, 0.0, 600.0)
    a1, a2 = way(outer[:3]), way(outer[2:])
    hole = way(ring(100.0, 100.0, 100.0))
    relations.append(
        Relation(
            id=new_id(),
            members=[("w", a1, "outer"), ("w", a2, "outer"), ("w", hole, "inner")],
            tags={**SOLAR_PLANT, "name": "Farma Alfa", "plant:output:electricity": "65 MW"},
        )
    )
    # B: untagged, 900 m × 900 m = 81 ha → 64,8 MW from its area; no name.
    b = way(ring(0.0, 30_000.0, 900.0))
    relations.append(Relation(id=new_id(), members=[("w", b, "outer")], tags=SOLAR_PLANT))
    # C: a 20 MW plant relation: an OZE object, not a large farm.
    c = way(ring(0.0, 60_000.0, 300.0))
    relations.append(
        Relation(
            id=new_id(), members=[("w", c, "")], tags={**SOLAR_PLANT, "plant:output:electricity": "20 MW"}
        )
    )
    # D: a relation whose member way is missing (cut off at the border): skipped.
    relations.append(Relation(id=new_id(), members=[("w", 999_999, "outer")], tags=SOLAR_PLANT))
    # E: a 1 km² panel field mapped as power=generator: not a plant, so never a "large PV farm".
    way(ring(0.0, 90_000.0, 1000.0), {"power": "generator", "generator:source": "solar"})
    with osmium.SimpleWriter(str(path)) as w:
        for obj in (*nodes, *ways, *relations):
            if isinstance(obj, Node):
                w.add_node(obj)
            elif isinstance(obj, Way):
                w.add_way(obj)
            else:
                w.add_relation(obj)
    return path


@pytest.fixture
def objects(tmp_path: Path):  # type: ignore[no-untyped-def]
    return read_res(_write_pbf(tmp_path / "pv.osm.pbf"))


def test_plant_multipolygons_are_read_with_their_rings(objects) -> None:  # type: ignore[no-untyped-def]
    plants = objects[objects["power"] == "plant"].sort_values("osm_id").reset_index(drop=True)
    assert len(plants) == 3  # A, B, C; D has no member way
    assert (plants["osm_id"] >= RELATION_ID_OFFSET).all()
    a = plants.iloc[0]
    assert a["name"] == "Farma Alfa"
    assert a["mw"] == pytest.approx(65.0)
    assert a.geometry.area == pytest.approx(600 * 600 - 100 * 100, rel=0.02)  # the hole is cut out
    assert plants.iloc[1]["mw"] == pytest.approx(81 * SOLAR_MW_PER_HA, rel=0.02)


def test_plant_relations_now_form_oze_clusters(objects) -> None:  # type: ignore[no-untyped-def]
    mws = sorted(res_clusters(objects)["mw"])
    assert mws[:3] == pytest.approx([20.0, 65.0, 81 * SOLAR_MW_PER_HA], rel=0.02)


def test_the_farm_layer_keeps_solar_plants_of_50_mw_or_more(objects) -> None:  # type: ignore[no-untyped-def]
    layer = pv_farm_layer(objects, as_of=None)
    assert sorted(layer.names) == ["", "Farma Alfa"]
    assert sorted(layer.mw) == pytest.approx([65.0, 81 * SOLAR_MW_PER_HA], rel=0.02)


def _site_south_of_a(objects, gap_m: float) -> Site:  # type: ignore[no-untyped-def]
    a = objects[objects["name"] == "Farma Alfa"].geometry.iloc[0]
    x0, y0, _, _ = a.bounds
    return Site("s1", None, ("p1",), Point(x0 + 300, y0 - gap_m - 10).buffer(10), 12.0, 0.9, 72.0, False)


def test_the_fact_names_the_nearest_farm_and_is_not_scored(objects) -> None:  # type: ignore[no-untyped-def]
    cfg = load_scoring()
    layers = SiteLayers(pv_farms=pv_farm_layer(objects, as_of=None))
    f = build_site_features(_site_south_of_a(objects, 4_000), layers, cfg)
    assert f.dist_pv_farm_50mw_km is not None
    assert f.dist_pv_farm_50mw_km.value == pytest.approx(4.0, abs=0.05)
    assert f.dist_pv_farm_50mw_km.source_id == "osm_power"
    assert f.dist_pv_farm_50mw_km.confidence == "estimated"
    assert f.pv_farm_50mw_name is not None and f.pv_farm_50mw_name.value == "Farma Alfa"
    assert f.pv_farm_50mw_mw is not None and f.pv_farm_50mw_mw.value == pytest.approx(65.0)
    without = build_site_features(_site_south_of_a(objects, 4_000), SiteLayers(), cfg)
    assert without.dist_pv_farm_50mw_km is None and without.pv_farm_50mw_name is None
    assert score_site(f, cfg).score == score_site(without, cfg).score  # informational only


def _fact(value: object) -> dict[str, object]:
    return {"value": value, "source_id": "osm_power", "as_of": "2026-12-01", "confidence": "estimated"}


def _power(features: dict[str, object]):  # type: ignore[no-untyped-def]
    detail = {"score": {}, "features": features}
    return next(w for w in propose_rag(detail, PowerEvidence(), load_scoring()) if w.key == "power")


def test_rtb_names_a_farm_in_range_with_the_experts_note() -> None:
    power = _power(
        {
            "dist_pv_farm_50mw_km": _fact(4.2),
            "pv_farm_50mw_name": _fact("Farma Alfa"),
            "pv_farm_50mw_mw": _fact(65.0),
        }
    )
    line = next(r for r in power.reasons if "Farma PV" in r.text_pl)
    assert "„Farma Alfa” (65 MW) w odległości 4,2 km" in line.text_pl
    assert "chętnie przyjmie duży odbiór" in line.text_pl
    assert (line.source_id, line.as_of) == ("osm_power", "2026-12-01")
    assert power.status == "yellow"  # set by the missing evidence, not by the farm


def test_rtb_says_when_no_farm_is_in_range_or_known() -> None:
    far = _power({"dist_pv_farm_50mw_km": _fact(48.0), "pv_farm_50mw_name": _fact("Farma Beta")})
    texts = [r.text_pl for r in far.reasons]
    assert "Najbliższa farma PV ≥ 50 MW: 48 km (dalej niż 20 km); szacunek z OSM." in texts
    assert not any("Beta" in t for t in texts)
    unknown = [r.text_pl for r in _power({}).reasons]
    assert "Farma PV ≥ 50 MW: brak danych w OSM." in unknown


def test_the_power_workstream_lists_the_experts_checks_without_changing_its_status() -> None:
    power = _power({"dist_line110_km": _fact(0.5), "dist_gpz110_km": _fact(2.0)})
    texts = [r.text_pl for r in power.reasons]
    for line in POWER_CHECKLIST_PL:
        assert line in texts
    assert len(POWER_CHECKLIST_PL) == 4
    joined = " ".join(POWER_CHECKLIST_PL)
    for needle in ("dwustronne", "osobne pole", "miejsce na nowe pole", "Natura 2000", "H4/H6", "sprzęgło"):
        assert needle in joined
    documented = propose_rag(
        {"score": {}, "features": {"dist_line110_km": _fact(0.5), "dist_gpz110_km": _fact(2.0)}},
        PowerEvidence(level="agreement_signed"),
        load_scoring(),
    )
    assert next(w for w in documented if w.key == "power").status == "green"  # checklist adds no status


def test_the_facts_table_lists_the_farm() -> None:
    rows = {r.key: r for r in facts_table({"features": {"dist_pv_farm_50mw_km": _fact(4.2)}})}
    assert rows["dist_pv_farm_50mw_km"].value == 4.2
    assert rows["dist_pv_farm_50mw_km"].confidence == "estimated"
    assert rows["pv_farm_50mw_name"].confidence == "missing"
