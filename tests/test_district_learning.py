from district_learning import (
    get_learned_district_rules,
    learn_district_rule,
    normalize_district_rule_key,
)
from district_options import get_district_options
from listing_format import extract_rooms, format_rooms
import youla_parser


def test_district_options_cover_all_static_and_house_rule_labels():
    options = get_district_options()
    assert "Центр Суворовский" in options
    assert "Центр Глобус" in options
    assert "Арбеково Застава" in options
    hidden = {
        "Арбеково западное", "Арбеково поселок", "Арбековская застава",
        "Бессоновка", "Бригада М", "Глобус", "Западная поляна",
        "Заречный", "Заря-1", "Маньчжурия", "Мичурин", "Стрела",
        "Междуречье", "Глобус центр", "Автодром", "Автоодром",
        "Бугровка", "Весёловка", "Буратино", "Пенза -2",
        "Терновка Междуречье", "Терновка Гидрострой",
        "Терновский Гидрострой", "Суворовский Центр", "Центр Суворовский",
        "Кривозерье", "Монтажный", "Центр ПГУ",
    }
    assert hidden.isdisjoint(options)
    assert "Терновка" in options


def test_normalize_district_rule_key_handles_compound_house_number():
    assert normalize_district_rule_key(
        "Пенза, улица Лермонтова, 3 к2"
    ) == ("address", "лермонтова|3 к2", "лермонтова", "3 к2")


def test_learned_exact_address_overrides_only_generic_street_fallback(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {"неизвестная|4": "ПГУ"}, "street": {}},
    )
    assert youla_parser.get_district_by_address(
        "Пенза, улица Неизвестная, 4"
    ) == "ПГУ"


def test_curated_exact_address_rule_has_priority_over_learned_rule(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {"лермонтова|3": "Центр"}, "street": {}},
    )
    assert youla_parser.get_district_by_address(
        "Пенза, улица Лермонтова, 3"
    ) == "ПГУ"


def test_special_house_rule_has_priority_over_learned_exact_rule(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {"строителей|90": "ПГУ"}, "street": {}},
    )
    assert youla_parser.get_district_by_address(
        "Пенза, проспект Строителей, 90"
    ) == "Арбеково дальнее"
    assert youla_parser.get_district_by_address(
        "Пенза, проспект Строителей, 90 к2"
    ) == "Арбеково дальнее"


def test_curated_street_rule_has_priority_over_learned_street_rule(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {}, "street": {"соборная": "Центр"}},
    )
    assert youla_parser.get_district_by_address(
        "Пенза, Соборная улица"
    ) == "Терновка Спутник"


def test_learned_street_rule_is_used_only_as_final_fallback(monkeypatch):
    monkeypatch.setattr(
        youla_parser,
        "_LEARNED_DISTRICT_RULES",
        {"address": {}, "street": {"неизвестная": "ПГУ"}},
    )
    assert youla_parser.get_district_by_address(
        "Пенза, Неизвестная улица"
    ) == "ПГУ"


def test_manual_learning_does_not_override_curated_rules():
    assert learn_district_rule(
        "Пенза, улица Лермонтова, 3", "Центр"
    ) == {"status": "protected_exact_rule"}
    assert learn_district_rule(
        "Пенза, проспект Строителей, 90", "ПГУ"
    ) == {"status": "protected_house_rule"}
    assert learn_district_rule(
        "Пенза, Соборная улица", "Центр"
    ) == {"status": "protected_street_rule"}


def test_room_formatter_preserves_house_and_room_types():
    assert format_rooms("Дом") == "Дом"
    assert format_rooms("Комната") == "Комната"
    assert format_rooms("2х комнатная квартира") == "2х комнатная квартира"
    assert format_rooms("3х комнатная квартира") == "3х комнатная квартира"
    assert extract_rooms("Дом") == "Дом"
    assert extract_rooms("Комната") == "Комната"


class _FakeCursor:
    def __init__(self, insert_row=None, existing_row=None):
        self.insert_row = insert_row
        self.existing_row = existing_row
        self.row = None
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, _params=None):
        if "INSERT INTO district_learning_rules" in query:
            self.row = self.insert_row
        elif "SELECT district" in query:
            self.row = self.existing_row
        elif "SELECT rule_type" in query:
            self.rows = [
                ("address", "лермонтова|3 к2", "ПГУ"),
                ("street", "неизвестная", "Центр"),
            ]

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class _FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.fake_cursor

    def close(self):
        pass


def test_manual_learning_inserts_new_rule_without_overwriting_existing():
    db = _FakeConnection(_FakeCursor(insert_row=("ПГУ",)))
    result = learn_district_rule(
        "Пенза, улица Неизвестная, 4", "ПГУ", user_id=7, connection=db,
    )
    assert result == {"status": "saved", "district": "ПГУ"}


def test_manual_learning_reports_conflict_without_overwriting_existing():
    db = _FakeConnection(_FakeCursor(insert_row=None, existing_row=("ПГУ",)))
    result = learn_district_rule(
        "Пенза, улица Неизвестная, 4", "Центр", user_id=7, connection=db,
    )
    assert result == {"status": "existing_rule_conflict", "district": "ПГУ"}


def test_learned_rules_can_be_loaded_for_parser_snapshot():
    db = _FakeConnection(_FakeCursor())
    rules = get_learned_district_rules(connection=db)
    assert rules == [
        {"rule_type": "address", "normalized_key": "лермонтова|3 к2", "district": "ПГУ"},
        {"rule_type": "street", "normalized_key": "неизвестная", "district": "Центр"},
    ]
