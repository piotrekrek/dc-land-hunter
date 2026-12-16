"""Estimated IT power: project MW over the configured PUE (display only, no score impact)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from dclh_api.routers import sites
from dclh_pipeline.config import Target, load_scoring
from dclh_pipeline.settings import get_settings


def test_the_shipped_config_gives_48_mw_it_for_60_mw() -> None:
    assert load_scoring().target.pue == 1.25
    assert sites.it_power_of(60.0) == pytest.approx((48.0, 1.25))


def test_pue_below_one_is_rejected() -> None:
    target = load_scoring().target.model_dump()
    with pytest.raises(ValidationError):
        Target.model_validate({**target, "pue": 0.9})


def test_a_config_without_pue_defaults_to_1_25() -> None:
    target = load_scoring().target.model_dump()
    del target["pue"]
    assert Target.model_validate(target).pue == 1.25


def test_a_changed_pue_on_disk_is_picked_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = get_settings().config_dir / "scoring.yaml"
    data = yaml.safe_load(src.read_text(encoding="utf-8"))
    (tmp_path / "scoring.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(get_settings(), "config_dir", tmp_path)
    assert sites.it_power_of(60.0)[1] == 1.25
    data["target"]["pue"] = 1.5
    path = tmp_path / "scoring.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))  # a new mtime even on coarse clocks
    assert sites.it_power_of(60.0) == pytest.approx((40.0, 1.5))
