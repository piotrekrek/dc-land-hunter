"""Which GPZ a published MW belongs to, in words. One text for the card, the score, MCP and the RTB annex."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_QUOTED = re.compile(r"[„\"]([^”\"]+)[”\"]")
_VOLTAGE = re.compile(r"\b\d{1,3}(?:\s*/\s*\d{1,3})*\s*kv\b", re.IGNORECASE)
_KIND = re.compile(
    r"^(?:(?:stacja elektroenergetyczna|stacja|podstacja|gpz|rpz|se)\b[\s:-]*)+", re.IGNORECASE
)
_SECTION = re.compile(r"\s+sekcja\s+\d+\s*$", re.IGNORECASE)


def station_label(name: str | None) -> str | None:
    """ "GPZ Kiedrzyn" from what OSM or an operator writes; None when no name is left.

    "Stacja elektroenergetyczna 110/15kV „SE Kiedzyn”" -> "GPZ Kiedzyn", "Łabędy* sekcja 2" -> "GPZ Łabędy".
    """
    text = " ".join((name or "").replace("*", " ").split())
    if quoted := _QUOTED.search(text):
        text = quoted.group(1)
    text = _SECTION.sub("", _VOLTAGE.sub(" ", text)).strip()
    text = " ".join(_KIND.sub("", text).split()).strip(" ,-")
    return f"GPZ {text}" if text else None


def _km(value: float) -> str:
    return f"{value:.1f} km".replace(".", ",")


_NOTE = "Dane dotyczą stacji "


def without_station(text: str) -> str:
    """`text` without the station note at its end, so a newer note replaces it instead of following it."""
    return text.split(_NOTE, 1)[0].rstrip()


def published_gpz_text(detail: Mapping[str, Any] | None) -> str | None:
    """The station the MW was published for and, when there is one, the nearer station without data.

    None for a site measured before the station was stored: its MW stays, but nobody can say whose it is.
    """
    if not detail:
        return None
    group = f", grupa {detail['group']}" if detail.get("group") else ""
    text = f"{_NOTE}{detail['label']} ({_km(detail['km'])} od terenu{group})."
    nearer = detail.get("nearer")
    if nearer:
        name = nearer["label"] or "GPZ bez nazwy na mapie"
        text += f" Bliżej jest {name} ({_km(nearer['km'])}), ale nie mamy dla niego danych o mocy."
    return text
