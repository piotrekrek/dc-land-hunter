"""Report `granice`: what a search one powiat at a time does to land on powiat borders, against other ways.

Everything runs on frozen data with the production functions, and changes no rule and no stored site:

- A `per_powiat`: the search before joining. Each powiat keeps the parcels it owns and clusters them alone.
- B `joint`: the same parcels, clustered together across the borders.
- C `approximate_buffer`: A with the grid distance as before 29.12.2026, a polygon that lies up to 0.5% inside
  the circle; and `wider_seed`, which must find what A finds.
- D `no_parcel_minimum`: A and B without the minimum parcel size before clustering.
- F `production_joining`: what the searches do since 31.12.2026 (`search.join_across_powiats`): A, then the
  pieces at the borders joined with the neighbours' stored ones, powiat by powiat.
- E `compact_minimum`: A with a lower minimum area inside the `area_zones` circles (Warsaw), an experiment.

It also counts sites whose largest piece without a gap is under the minimum (gaps of up to 5 m join parcels).

Meant for an isolated copy: a joint search of large powiats takes minutes and memory.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
from shapely import box, union_all
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import ScoringConfig, load_scoring, load_sources
from dclh_pipeline.layers import load_static_layers, powiat_unit
from dclh_pipeline.model.features import GridIndex
from dclh_pipeline.model.joining import Joined, Piece, border_pieces, join_pieces
from dclh_pipeline.model.sites import Parcel, Site, cluster_sites
from dclh_pipeline.qa.common import envelope, share
from dclh_pipeline.scoring.zones import area_zone, split_minimum, zoned_config
from dclh_pipeline.search import (
    BUFFER_SEGMENTS,
    _prefilter_limits,
    grid_seed_area,
    near_grid,
    owned_by,
    seed_tiles,
)
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore, object_path
from dclh_pipeline.sources.egib import BBox, _combine, read_page

VARIANTS = (
    "A_per_powiat",
    "B_joint",
    "D_per_powiat_no_parcel_minimum",
    "D_joint_no_parcel_minimum",
    "E_compact_minimum",
)
COMPACT_HA = 3.0  # the experimental minimum near Warsaw (production: 5 ha)


@dataclass
class Frozen:
    """The parcels of some neighbouring powiats, each with its owner and whether it is near the grid."""

    areas: Mapping[str, BaseGeometry]
    parcels: gpd.GeoDataFrame  # columns: parcel_id, owner (teryt, or None), near (as its owner sees it)
    multiply_assigned: int
    near_joint: np.ndarray = field(repr=False)


def freeze(
    areas: Mapping[str, BaseGeometry], parcels: gpd.GeoDataFrame, grid: GridIndex, cfg: ScoringConfig
) -> Frozen:
    """Give each parcel its owner by the production rule: the powiat of its representative point."""
    frame = parcels.drop_duplicates("parcel_id").reset_index(drop=True)
    points = frame.geometry.representative_point()
    owner = np.full(len(frame), None, dtype=object)
    near = np.zeros(len(frame), dtype=bool)
    times = np.zeros(len(frame), dtype=int)
    before: list[BaseGeometry] = []
    for teryt, area in sorted(areas.items()):
        touching = [g for g in before if g.intersects(area)]
        mine = owned_by(points, area, union_all(touching) if touching else None)
        times += mine
        owner[mine] = teryt
        if mine.any():
            near[mine] = near_grid(frame.geometry[mine], area, grid, cfg.prefilter)
        before.append(area)
    frame["owner"], frame["near"] = owner, near
    joint = near_grid(frame.geometry, union_all(list(areas.values())), grid, cfg.prefilter)
    return Frozen(areas, frame, int((times > 1).sum()), joint & np.array([o is not None for o in owner]))


def _clusters(
    rows: gpd.GeoDataFrame, area: BaseGeometry, cfg: ScoringConfig, min_parcel_ha: float
) -> list[Site]:
    """The clusters of any size, as a search makes them."""
    big = rows[rows.geometry.area / 10_000 >= min_parcel_ha]
    return cluster_sites(
        [Parcel(str(i), None, g) for i, g in zip(big["parcel_id"], big.geometry, strict=True)],
        mw_per_ha=cfg.target.mw_per_ha,
        split_suggestion_ha=cfg.target.large_site_split_ha,
        max_site_ha=cfg.target.large_site_split_ha,
        min_piece_ha=split_minimum(cfg, area),
    )


def _large_enough(sites: Iterable[Site], cfg: ScoringConfig) -> list[Site]:
    return [s for s in sites if s.area_ha >= zoned_config(cfg, area_zone(cfg, s.geom)).target.ha_min]


def _sites(
    rows: gpd.GeoDataFrame, area: BaseGeometry, cfg: ScoringConfig, min_parcel_ha: float
) -> list[Site]:
    return _large_enough(_clusters(rows, area, cfg, min_parcel_ha), cfg)


def per_powiat(frozen: Frozen, cfg: ScoringConfig, min_parcel_ha: float) -> list[Site]:
    p = frozen.parcels
    return [
        site
        for teryt, area in sorted(frozen.areas.items())
        for site in _sites(p[(p["owner"] == teryt) & p["near"]], area, cfg, min_parcel_ha)
    ]


def joint(frozen: Frozen, cfg: ScoringConfig, min_parcel_ha: float) -> list[Site]:
    area = union_all(list(frozen.areas.values()))
    return _sites(frozen.parcels[frozen.near_joint], area, cfg, min_parcel_ha)


def searched_in_turn(
    pieces: Mapping[str, Sequence[Piece]], order: Iterable[str], cfg: ScoringConfig
) -> dict[str, Joined]:
    """The joined sites after searching the powiaty in `order`, as `write_sites` keeps them: a search replaces
    the joined sites its powiat is part of, and a piece in any other joined site is taken. Land under the
    minimum is not kept, so its pieces stay free for the next powiat."""
    joined: dict[str, Joined] = {}
    searched: set[str] = set()
    for teryt in order:
        joined = {i: j for i, j in joined.items() if teryt not in j.powiats}
        taken = {pid for j in joined.values() for pid in j.site.parcel_ids}
        free = [p for t in sorted(searched - {teryt}) for p in pieces[t] if taken.isdisjoint(p.parcel_ids)]
        for j in join_pieces(
            pieces[teryt], free, max_ha=cfg.target.large_site_split_ha, mw_per_ha=cfg.target.mw_per_ha
        ):
            if _large_enough([j.site], cfg):
                joined[j.site.site_id] = j
        searched.add(teryt)
    return joined


def production_joining(
    frozen: Frozen, before: Sequence[Site], cfg: ScoringConfig, owner: Mapping[str, str]
) -> dict[str, Any]:
    p = frozen.parcels
    pieces = {
        teryt: border_pieces(
            _clusters(p[(p["owner"] == teryt) & p["near"]], area, cfg, cfg.search.min_parcel_ha), area, teryt
        )
        for teryt, area in frozen.areas.items()
    }
    order = sorted(pieces)
    joined = searched_in_turn(pieces, order, cfg)
    again = searched_in_turn(pieces, order * 2, cfg)
    backwards = searched_in_turn(pieces, order[::-1], cfg)
    large = [j.site for j in joined.values()]
    inside = {pid for s in large for pid in s.parcel_ids}
    after = [s for s in before if inside.isdisjoint(s.parcel_ids)] + large
    times = Counter(pid for s in after for pid in s.parcel_ids)
    return {
        "sites": len(after),
        "joined_sites": len(large),
        "compared_with_per_powiat": compare(before, after, owner),
        "parcels_in_two_sites": sum(n > 1 for n in times.values()),
        "changed_by_a_second_round": len(set(joined) ^ set(again)),
        "not_found_in_reverse_order": len(set(joined) - set(backwards)),
        "note": "`parcels_in_two_sites` must be 0. Where three or more pieces compete, the order of the "
        "searches decides which are joined, so the last two numbers can be above 0.",
    }


def compare(old: Sequence[Site], new: Sequence[Site], owner: Mapping[str, str]) -> dict[str, Any]:
    """What becomes of the old sites, by the parcels shared. Each new site has one kind."""
    of_old = {pid: i for i, s in enumerate(old) for pid in s.parcel_ids}
    of_new = {pid: i for i, s in enumerate(new) for pid in s.parcel_ids}
    kinds: Counter[str] = Counter()
    crossing: Counter[str] = Counter()
    review = 0
    gained_ha = 0.0
    for site in new:
        sources = {of_old[p] for p in site.parcel_ids if p in of_old}
        if not sources:
            kind = "new"
        elif len(sources) > 1:
            kind = "merge"
        else:
            kind = "same" if set(old[next(iter(sources))].parcel_ids) == set(site.parcel_ids) else "changed"
            if kind == "changed" and set(old[next(iter(sources))].parcel_ids) < set(site.parcel_ids):
                kind = "extension"
        kinds[kind] += 1
        if len({owner[p] for p in site.parcel_ids}) > 1:
            crossing[kind] += 1
            # The grid cut of an oversized cluster ignores what a buyer would call one plot.
            review += "split_cluster" in site.flags
        if kind == "new":
            gained_ha += site.area_ha
    split = sum(len({of_new[p] for p in s.parcel_ids if p in of_new}) > 1 for s in old)
    lost = sum(not any(p in of_new for p in s.parcel_ids) for s in old)
    names = ("same", "new", "extension", "merge", "changed")
    return {
        "sites_before": len(old),
        "sites_after": len(new),
        **{k: kinds[k] for k in names},
        "old_sites_split": split,
        "old_sites_lost": lost,
        "new_sites_ha": round(gained_ha, 1),
        "cross_border_sites": sum(crossing.values()),
        "cross_border_by_kind": {k: crossing[k] for k in names if crossing[k]},
        "cross_border_for_manual_review": review,
    }


def with_compact_minimum(cfg: ScoringConfig, ha_min: float) -> ScoringConfig:
    """The config with at most `ha_min` as the minimum inside the area zones. For this comparison only."""
    zones = tuple(z.model_copy(update={"ha_min": min(z.ha_min, ha_min)}) for z in cfg.area_zones)
    return cfg.model_copy(update={"area_zones": zones})


def contiguity(sites: Sequence[Site], cfg: ScoringConfig) -> dict[str, Any]:
    """Sites that reach the minimum only by adding pieces with a gap (a road, a ditch) between them."""
    short = [
        s
        for s in sites
        if max(g.area for g in getattr(s.geom, "geoms", [s.geom])) / 10_000
        < zoned_config(cfg, area_zone(cfg, s.geom)).target.ha_min
    ]
    in_pieces = sum(len(getattr(s.geom, "geoms", [s.geom])) > 1 for s in sites)
    return {
        "sites_in_pieces": in_pieces,
        "largest_piece_under_minimum": share(len(short), len(sites), "sites of A_per_powiat"),
    }


def approximate_near(frozen: Frozen, grid: GridIndex, cfg: ScoringConfig, widen: float) -> np.ndarray:
    """Which owned parcels a buffer polygon `widen` times the distance finds (1.0 is the rule before)."""
    p = frozen.parcels
    out = np.zeros(len(p), dtype=bool)
    for teryt, area in frozen.areas.items():
        mine = (p["owner"] == teryt).to_numpy()
        buffers = [
            g.buffer(limit * widen, quad_segs=BUFFER_SEGMENTS)
            for index, limit in _prefilter_limits(grid, cfg.prefilter)
            for g in index.within_m(area, limit * widen)
        ]
        if mine.any() and buffers:
            out[mine] = p.geometry[mine].intersects(union_all(buffers).intersection(area)).to_numpy()
    return out


def borders_data(
    areas: Mapping[str, BaseGeometry], parcels: gpd.GeoDataFrame, grid: GridIndex, cfg: ScoringConfig
) -> dict[str, Any]:
    frozen = freeze(areas, parcels, grid, cfg)
    p, minimum = frozen.parcels, cfg.search.min_parcel_ha
    near = p["near"].to_numpy()
    owned = p["owner"].notna().to_numpy()
    owner = dict(zip(p["parcel_id"].astype(str), p["owner"], strict=True))
    a, b = per_powiat(frozen, cfg, minimum), joint(frozen, cfg, minimum)
    a0, b0 = per_powiat(frozen, cfg, 0.0), joint(frozen, cfg, 0.0)
    compact_cfg = with_compact_minimum(cfg, COMPACT_HA)
    e = per_powiat(frozen, compact_cfg, minimum)
    old_rule = approximate_near(frozen, grid, cfg, 1.0)
    exact_widen = 1 / math.cos(math.pi / (4 * BUFFER_SEGMENTS))
    wide = approximate_near(frozen, grid, cfg, exact_widen * 1.02)
    names = sorted(areas)
    pairs = [(x, y) for i, x in enumerate(names) for y in names[i + 1 :] if areas[x].distance(areas[y]) <= 5]
    small = near & (p.geometry.area.to_numpy() / 10_000 < minimum)
    everywhere = union_all(list(areas.values()))
    inside = p.geometry.representative_point().intersects(everywhere).to_numpy()
    return {
        "powiaty": names,
        "powiaty_without_parcels": [t for t in names if not (p["owner"] == t).any()],
        "border_pairs": len(pairs),
        "parcels": {
            "fetched": len(p),
            "owned": int(owned.sum()),
            "outside_the_powiaty": int((~owned & ~inside).sum()),
            "unassigned": int((~owned & inside).sum()),
            "multiply_assigned": frozen.multiply_assigned,
            "near_grid": int(near.sum()),
            "near_grid_only_when_joint": int((frozen.near_joint & ~near).sum()),
            "below_min_parcel": int(small.sum()),
        },
        "retrieval": {
            "missed_by_the_approximate_buffer": int((near & ~old_rule).sum()),
            "missed_by_a_2_pct_wider_seed": int((near & ~wide).sum()),
            "note": "The second number must be 0: a wider download changes nothing once distances are exact.",
        },
        "variants": {
            name: {"sites": len(s), "ha": round(sum(x.area_ha for x in s), 1)}
            for name, s in zip(VARIANTS, (a, b, a0, b0, e), strict=True)
        },
        "joint_vs_per_powiat": compare(a, b, owner),
        "no_parcel_minimum_vs_per_powiat": compare(a, a0, owner),
        "no_parcel_minimum_joint_vs_joint": compare(b, b0, owner),
        "compact_minimum_vs_per_powiat": {"ha_min_in_area_zones": COMPACT_HA, **compare(a, e, owner)},
        "production_joining": production_joining(frozen, a, cfg, owner),
        "contiguity": contiguity(a, cfg),
        "meaning": "Sites are clusters of the minimum area before scoring and filters. `merge` joins two "
        "or more sites, `extension` keeps one and adds parcels, `changed` regroups an oversized cluster.",
    }


def _on_disk(objects: Path, sha: str, suffix: str) -> Path:
    """Like `stored_object`, without its download from R2."""
    plain = object_path(objects, sha, suffix)
    packed = plain.with_name(plain.name + ".gz")
    return packed if packed.exists() else plain


def parcels_from_snapshots(
    store: SnapshotStore, areas: Iterable[BaseGeometry]
) -> tuple[gpd.GeoDataFrame, int, set[BBox]]:
    """Parcels of the stored EGiB pages whose tile touches one of the areas, the newest copy of each tile,
    how many stored downloads are not on this disk (older ones move to R2; this report downloads nothing), and
    the tiles found."""
    wanted = union_all(list(areas))
    pages: dict[BBox, list[Path]] = {}
    absent = 0
    for snap in store.history("egib"):  # oldest first, so a newer copy of a tile replaces an older one
        if not snap.path.exists():
            absent += 1
            continue
        for tile in json.loads(snap.path.read_text(encoding="utf-8"))["tiles"]:
            if box(*tile["bbox"]).intersects(wanted):
                pages[tuple(tile["bbox"])] = [
                    _on_disk(snap.path.parents[1], page["sha256"], page["suffix"])
                    for page in tile["pages"]
                    if page["returned"]
                ]
    if not pages:
        raise ValueError(f"no EGiB tiles for these powiaty here ({absent} stored downloads are elsewhere)")
    files = [path for paths in pages.values() for path in paths]
    if gone := sum(not path.exists() for path in files):
        raise ValueError(f"{gone} of {len(files)} EGiB pages are not here: the sample would have holes")
    return _combine([read_page(path) for path in files]), absent, set(pages)


def borders_report(teryts: Sequence[str]) -> dict[str, Any]:
    """The report for the given neighbouring powiaty, from the stored PRG, OSM and EGiB snapshots."""
    settings = get_settings()
    store, cfg = SnapshotStore(settings.raw_dir), load_scoring()
    static = load_static_layers(settings, load_sources(), cfg, store)
    areas = {t: powiat_unit(static, t).geometry for t in teryts}
    parcels, absent, tiles = parcels_from_snapshots(store, areas.values())
    needed = {t for a in areas.values() for t in seed_tiles(grid_seed_area(a, static.grid, cfg.prefilter))}
    data = borders_data(areas, parcels, static.grid, cfg)
    if empty := data["powiaty_without_parcels"]:
        raise ValueError(f"no stored parcels of {', '.join(empty)}: there is no border to compare")
    data["tiles"] = {"needed": len(needed), "stored": len(needed & tiles)}
    counts = data["parcels"]
    gone = len(needed - tiles)
    return envelope(
        "granice",
        data,
        generated_at=datetime.now(UTC),
        data_as_of=static.osm_snapshot.fetched_at,
        snapshot_id=f"osm-{static.osm_snapshot.sha256[:12]}",
        population=counts["owned"] + counts["unassigned"],
        missing=counts["unassigned"],
        warnings=[
            *(
                [f"{absent} stored EGiB downloads are not on this disk; some tiles can be older"]
                if absent
                else []
            ),
            *([f"{gone} tiles near the grid were never stored: their land is not counted"] if gone else []),
        ],
        limitations=[
            "A sample of powiaty, made on an isolated copy; it says nothing about powiaty it does not name.",
            "Only tiles near the grid are stored, as a search downloads them.",
            "The results change no production rule. Sites are counted before the hard filters.",
        ],
    )
