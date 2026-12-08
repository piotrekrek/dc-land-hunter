"""The basemap proxy talks to a third party (OpenFreeMap). Caddy passes the browser's headers on by default, so
until 08.12.2026 every tile request carried our session cookie and the user's IP. Each must be stripped."""

import re

import pytest

from dclh_pipeline.settings import REPO_ROOT

CADDYFILE = REPO_ROOT / "infra" / "Caddyfile"
STRIPPED = ["Cookie", "Authorization", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto"]


def _basemap_proxy_block() -> str:
    text = CADDYFILE.read_text()
    match = re.search(
        r"handle_path /basemap/\* \{.*?reverse_proxy https://tiles\.openfreemap\.org \{(.*?)\}", text, re.S
    )
    assert match, "the /basemap/* reverse_proxy block was not found"
    return match.group(1)


@pytest.mark.parametrize("header", STRIPPED)
def test_basemap_proxy_strips_header(header: str) -> None:
    lines = [ln.strip() for ln in _basemap_proxy_block().splitlines()]
    assert f"header_up -{header}" in lines


def test_hsts_is_sent() -> None:
    assert 'Strict-Transport-Security "max-age=31536000"' in CADDYFILE.read_text()
