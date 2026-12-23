"""Turns place notes from many specialists into plain place names.

The same country arrives as "ZA", "SOUTH AFRICA", "South Africa (W-Cape Prov.)" and
"South Africa". All of them should answer "animals of South Africa".
"""

import json
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

COUNTRIES: dict[str, str] = json.loads(
    (Path(__file__).parent / "countries.json").read_text(encoding="utf-8")
)
SAME = {
    "usa": "United States", "u.s.a.": "United States", "united states of america": "United States",
    "uk": "United Kingdom", "great britain": "United Kingdom", "panamá": "Panama",
    "democratic republic of the congo": "DR Congo", "czech republic": "Czechia",
    "sumatera": "Sumatra", "jawa": "Java", "taiwan island": "Taiwan", "burma": "Myanmar",
    "europe & northern asia (excluding china)": "Europe and Northern Asia",
}  # fmt: skip
KNOWN = {name.casefold(): name for name in COUNTRIES.values()} | SAME
CODE = re.compile(r"[A-Z0-9]{1,4}(-[A-Z0-9]{1,3})?|\d+")
SPLIT = re.compile(r"[;,()/:]| - ")
COMMON = 20  # A name used this often on its own is a real place, not a one-off note.


def clean_places(areas: Iterable[str]) -> dict[str, list[str]]:
    """Every note, and the places it names. Notes that name none are left out."""
    counted = Counter(area.strip() for area in areas)
    common = {
        area.casefold(): area
        for area, count in counted.items()
        if count >= COMMON and not SPLIT.search(area) and _is_name(area)
    }
    found = {}
    for area in counted:
        places = _places(area, common)
        if places:
            found[area] = sorted(places)
    return found


def _is_name(text: str) -> bool:
    return 3 <= len(text) <= 40 and text[0].isalpha() and not CODE.fullmatch(text)


def _places(area: str, common: dict[str, str]) -> set[str]:
    if (country := COUNTRIES.get(area[:2])) and re.fullmatch(r"[A-Z]{2}(-[A-Z0-9]{1,3})?", area):
        return {country}
    if (same := KNOWN.get(area.casefold())) is not None:
        return {same}
    parts = [part.strip() for part in SPLIT.split(area)]
    places = set()
    for part in parts:
        key = part.casefold()
        if name := KNOWN.get(key) or common.get(key):
            places.add(name.title() if name.isupper() else name)
            # "Brazil Southeast" is also Brazil.
            first = next((n for k, n in KNOWN.items() if key.startswith(k + " ")), None)
            if first and first != "Guinea":
                places.add(first)
    if not places and len(parts) == 1 and _is_name(area):
        places.add(area.title() if area.isupper() else area)
    return places
