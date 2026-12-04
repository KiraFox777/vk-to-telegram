import ast
from pathlib import Path

import district_resolver
import youla_parser


ROOT = Path(__file__).resolve().parents[1]


def test_shared_resolver_keeps_curated_and_special_house_priorities():
    assert district_resolver.get_district_by_address(
        "Пенза, улица Лермонтова, 3"
    ) == "ПГУ"
    assert district_resolver.get_district_by_address(
        "Пенза, проспект Строителей, 90"
    ) == "Арбеково дальнее"


def test_shared_resolver_uses_learned_exact_address_as_fallback(monkeypatch):
    monkeypatch.setattr(
        district_resolver,
        "_LEARNED_DISTRICT_RULES",
        {"address": {"неизвестная|4": "ПГУ"}, "street": {}},
    )
    assert district_resolver.get_district_by_address(
        "Пенза, улица Неизвестная, 4"
    ) == "ПГУ"


def test_avito_and_cian_do_not_import_district_logic_from_youla():
    for filename in ("avito_parser.py", "cian_parser.py"):
        module = ast.parse((ROOT / filename).read_text(encoding="utf-8"))
        imports = [
            node.module
            for node in ast.walk(module)
            if isinstance(node, ast.ImportFrom)
        ]
        assert "youla_parser" not in imports
        assert "district_resolver" in imports



def test_legacy_youla_setter_updates_the_shared_resolver(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {}, "street": {}},
    )
    monkeypatch.setattr(
        district_resolver,
        "_LEARNED_DISTRICT_RULES",
        {"address": {}, "street": {}},
    )
    youla_parser.set_learned_district_rules([
        {
            "rule_type": "address",
            "normalized_key": "неизвестная|4",
            "district": "ПГУ",
        }
    ])
    assert district_resolver.get_district_by_address(
        "Пенза, улица Неизвестная, 4"
    ) == "ПГУ"
