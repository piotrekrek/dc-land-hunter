"""Stored sites joined across a powiat border, against a real PostGIS database."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from shapely.geometry import box
from sqlalchemy import text

from dclh_pipeline.db import session_scope
from dclh_pipeline.model.features import GeomIndex, Layer
from dclh_pipeline.model.joining import Piece, join_pieces
from dclh_pipeline.model.sites import FREE_LAND_FLAG, Parcel, parcel_site, parcels_site
from dclh_pipeline.rescore import rescore_all
from dclh_pipeline.scoring.joined_sites import free_pieces
from dclh_pipeline.scoring.run import ScoredSite, score_candidates, write_sites
from tests.unit.test_scoring_run import CFG, X0, Y0, layers

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]
AT = datetime(2026, 12, 31, tzinfo=UTC)
LAYERS = replace(layers(), buildings=Layer("bdot10k", GeomIndex([]), AT))
A, B, C = "0201", "0202", "0203"
AREAS = {
    A: box(X0 - 5_000, Y0, X0, Y0 + 5_000),
    B: box(X0, Y0, X0 + 5_000, Y0 + 5_000),
    C: box(X0, Y0 - 5_000, X0 + 5_000, Y0),
}
PIECES = {  # A 12 ha | B 16 ha above C 6 ha, all touching near the corner
    A: Piece(A, ("a",), box(X0 - 300, Y0, X0, Y0 + 400)),
    B: Piece(B, ("b",), box(X0, Y0, X0 + 400, Y0 + 400)),
    C: Piece(C, ("c",), box(X0, Y0 - 150, X0 + 400, Y0)),
}


@pytest.fixture(autouse=True)
def clean() -> Iterator[None]:
    def wipe() -> None:
        with session_scope() as session:
            for table in ("sites", "border_pieces", "site_history"):
                session.execute(text(f"DELETE FROM {table}"))

    wipe()
    yield
    wipe()


def search(
    powiat: str, *own: Piece, day: int = 0, small: tuple[ScoredSite, ...] = (), after_read: str = ""
) -> None:
    """What the search job does with one powiat, on synthetic land."""
    with session_scope() as session:
        others = free_pieces(session, powiat, AREAS[powiat])
        if after_read:
            session.execute(text(after_read))
        singles = [
            parcels_site(p.parcel_ids, p.geom, mw_per_ha=6, flags=[FREE_LAND_FLAG] if p.free_part else [])
            for p in own
        ]
        joined = {j.site.site_id: j for j in join_pieces(own, others, max_ha=80, mw_per_ha=6)}
        sites = [s for s in singles if s.area_ha >= 10] + [j.site for j in joined.values()]
        scored = [
            replace(s, powiats=joined[s.site.site_id].powiats) if s.site.site_id in joined else s
            for s in score_candidates(sites, LAYERS, CFG)
        ]
        write_sites(session, [*scored, *small], scored_at=AT + timedelta(days=day), powiat=powiat, pieces=own)


def stored() -> dict[str, tuple[str, bool, bool]]:
    """parcels -> (powiat, excluded, part of a joined site)"""
    with session_scope() as session:
        rows = session.execute(text("SELECT parcel_ids, powiat, excluded, joined_into FROM sites")).all()
        return {"+".join(r.parcel_ids): (r.powiat, r.excluded, r.joined_into is not None) for r in rows}


def events() -> list[tuple[str, str]]:
    with session_scope() as session:
        rows = session.execute(text("SELECT powiat, event FROM site_history ORDER BY id")).all()
        session.execute(text("DELETE FROM site_history"))
        return sorted((r.powiat, r.event) for r in rows)


def test_the_second_search_joins_the_land_and_hides_both_parts() -> None:
    search(A, PIECES[A])
    assert stored() == {"a": (A, False, False)}
    events()
    search(B, PIECES[B], day=1)
    assert stored() == {"a": (A, True, True), "b": (B, True, True), "a+b": (B, False, False)}
    assert events() == [(A, "dropped"), (B, "new")]
    with session_scope() as session:
        reason = session.execute(
            text("SELECT detail #>> '{score,exclusions,-1,reason_pl}' FROM sites WHERE parcel_ids = '{a}'")
        ).scalar_one()
    assert reason == "część większego terenu (28,0 ha) po obu stronach granicy powiatów"


def test_searching_either_side_again_changes_nothing() -> None:
    search(A, PIECES[A])
    search(B, PIECES[B], day=1)
    before = stored()
    events()
    for day, powiat in enumerate((A, B, A), 2):
        search(powiat, PIECES[powiat], day=day)
        assert stored() == before
    assert events() == []


def test_a_part_comes_back_when_the_land_across_the_border_is_gone() -> None:
    search(A, PIECES[A])
    search(B, PIECES[B], day=1)
    events()
    search(B, day=2)
    assert stored() == {"a": (A, False, False)}
    assert events() == [(A, "new"), (B, "dropped")]
    with session_scope() as session:
        row = session.execute(text("SELECT detail->'score' AS score FROM sites")).one()
    assert row.score["excluded"] is False
    assert all(e["key"] != "in_joined_site" for e in row.score["exclusions"])


def test_a_piece_below_the_minimum_is_only_kept_for_the_neighbour() -> None:
    search(C, PIECES[C])
    assert stored() == {}
    search(B, PIECES[B], day=1)
    assert stored() == {"b": (B, True, True), "b+c": (B, False, False)}


CUT = "SELECT parcel_ids FROM sites WHERE detail #>> '{features,cut_from_built_up,value}' = 'true'"


def test_a_stored_free_part_of_a_built_up_cluster_marks_the_joined_site() -> None:
    search(A, replace(PIECES[A], free_part=True))
    with session_scope() as session:
        assert [p.free_part for p in free_pieces(session, B, AREAS[B])] == [True]
    for day, powiat in enumerate((B, A, B), 1):  # hidden in the joined site, the part still carries the fact
        search(powiat, replace(PIECES[powiat], free_part=powiat == A), day=day)
        with session_scope() as session:
            rows = session.execute(text(CUT)).all()
        assert {"+".join(r.parcel_ids) for r in rows} == {"a", "a+b"}


def test_three_powiaty_and_a_piece_that_is_taken() -> None:
    search(C, PIECES[C])
    search(B, PIECES[B], day=1)  # b+c
    search(A, PIECES[A], day=2)  # b and c are taken by a site without A
    assert set(stored()) == {"a", "b", "b+c"} and stored()["a"] == (A, False, False)
    search(B, PIECES[B], day=3)  # B may re-join all it touches
    assert {k for k, v in stored().items() if not v[1]} == {"a+b+c"}
    search(A, day=4)  # A's land is gone: the joined site goes, b is on the list again
    assert stored() == {"b": (B, False, False)}
    search(C, PIECES[C], day=5)
    assert {k for k, v in stored().items() if not v[1]} == {"b+c"}


def test_land_taken_between_reading_and_writing_is_not_joined() -> None:
    search(A, PIECES[A])
    search(B, PIECES[B], day=1, after_read="DELETE FROM border_pieces")
    assert stored() == {"a": (A, False, False), "b": (B, False, False)}


def test_a_small_plot_inside_the_joined_land_leaves_the_list_too() -> None:
    (small,) = score_candidates(
        [replace(parcel_site(Parcel("c", None, PIECES[C].geom), mw_per_ha=6), site_id="site-plot")],
        layers(),
        CFG,
    )
    search(C, PIECES[C], small=(replace(small, kind="small"),))
    assert stored() == {"c": (C, False, False)}
    search(B, PIECES[B], day=1)
    assert stored()["c"] == (C, True, True)
    search(C, PIECES[C], day=2, small=(replace(small, kind="small"),))
    assert stored()["c"] == (C, True, True)


def test_without_pieces_everything_works_as_before() -> None:
    search(A, PIECES[A])
    search(B, PIECES[B], day=1)
    with session_scope() as session:  # joining switched off: the next search takes the joined sites apart
        sites = [parcels_site(("a",), PIECES[A].geom, mw_per_ha=6, flags=[])]
        write_sites(
            session, score_candidates(sites, layers(), CFG), scored_at=AT + timedelta(days=2), powiat=A
        )
        assert session.execute(text("SELECT count(*) FROM border_pieces WHERE powiat = '0201'")).scalar() == 0
    assert stored() == {"a": (A, False, False), "b": (B, False, False)}


def test_a_rescore_keeps_the_parts_hidden() -> None:
    search(A, PIECES[A])
    search(B, PIECES[B], day=1)
    before = stored()
    rescore_all(dry_run=False)
    assert stored() == before
