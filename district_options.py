"""Canonical labels offered by the Telegram district picker.

Keep the UI list derived from the same static sources used by the parser so
newly added parser districts automatically become selectable.
"""
from __future__ import annotations

import json
from pathlib import Path

from district_house_rules import STREET_HOUSE_RULES

_ROOT = Path(__file__).resolve().parent


def get_district_options() -> list[str]:
    values: set[str] = set()
    for filename in ("address_districts_final.json", "address_districts_streets.json"):
        path = _ROOT / filename
        with path.open("r", encoding="utf-8-sig") as source:
            mapping = json.load(source)
        for value in mapping.values():
            candidates = value if isinstance(value, list) else [value]
            for candidate in candidates:
                label = str(candidate or "").strip()
                if label:
                    values.add(label)

    for street_rules in STREET_HOUSE_RULES.values():
        for rule_set in street_rules.values():
            for _max_house, district in rule_set:
                label = str(district or "").strip()
                if label:
                    values.add(label)

    return sorted(values, key=lambda value: value.casefold())
