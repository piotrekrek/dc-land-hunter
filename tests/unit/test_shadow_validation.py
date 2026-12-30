from collections import Counter

import pytest

from scripts.shadow_score import WEIGHTS
from scripts.shadow_validation import plan, tune, validate


def sample():
    return [
        dict(
            site_id=str(i),
            v1=100 - i / 2,
            profile_score=i / 3,
            listed=i < 100,
            color="yellow" if i < 200 else "red",
            v1_color="yellow" if i < 200 else "red",
            excluded=i >= 200,
            stale=True,
            hold=False,
            priority=False,
            parts=dict.fromkeys(WEIGHTS, 0.5),
            penalty=0,
            confidence=80,
            critical=[],
            upside=i,
        )
        for i in range(240)
    ]


def test_budget():
    rows = sample()
    assert Counter(plan(rows, 100, "test").values()) == {"score": 60, "upside": 30, "explore": 10}
    assert plan(rows, 100, "test") == plan(rows[::-1], 100, "test")
    rows[0]["hold"] = True
    rows[1]["stale"] = False
    rows[120]["priority"] = True
    assert list(plan(rows, 2, "test")) == ["120", "2"]
    assert len(plan(rows, 500, "test")) == 198


def test_blind_and_complete():
    rows = sample()
    known = [str(i) for i in range(130, 145)]
    partial = validate(rows, known, {}, "test")
    assert partial["v2"]["10"] is None and not partial["meets_targets"]
    assert len(partial["blind"]) >= 100 and set(partial["blind"].values()) == {None}
    assert sum(map(len, partial["groups"].values())) == 100
    labels = {i: int(i) < 200 for i in partial["blind"]}
    assert validate(rows, known, labels, "test")["meets_targets"]
    assert not validate(rows, [], labels, "test")["meets_targets"]
    labels[partial["v2_rejected_sample"][0]] = True
    labels[partial["v2_rejected_sample"][1]] = True
    assert not validate(rows, known, labels, "test")["meets_targets"]


def test_training():
    rows = sample()
    with pytest.raises(ValueError):
        tune(rows, {})
    assert tune(rows, {str(i): i % 2 == 0 for i in range(200)}) == WEIGHTS
