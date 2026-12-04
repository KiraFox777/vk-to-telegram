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

    # These are legacy/overlapping labels that should not be offered in the
    # manual picker. Parser dictionaries and house rules remain untouched.
    hidden_labels = {
        "арбеково западное",
        "арбеково поселок",
        "арбековская застава",
        "бессоновка",
        "бригада м",
        "глобус",
        "западная поляна",
        "заречный",
        "заря-1",
        "маньчжурия",
        "мичурин",
        "стрела",
        "междуречье",
        "глобус центр",
        "автодром",
        "автоодром",
        "бугровка",
        "веселовка",
        "буратино",
        "пенза-2",
        "терновка междуречье",
        "терновка гидрострой",
        "терновский гидрострой",
        "суворовский центр",
        "центр суворовский",
        "кривозерье",
        "монтажный",
        "центр пгу",
    }
    values = {
        value for value in values
        if value.casefold().replace("ё", "е").strip().replace(" - ", "-").replace(" -", "-").replace("- ", "-") not in hidden_labels
    }
    return sorted(values, key=lambda value: value.casefold())
