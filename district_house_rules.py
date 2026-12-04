STREET_HOUSE_RULES = {
    "строителей": {
        "even": [
            (88, "Арбеково ближнее"),
            (10**9, "Арбеково дальнее"),
        ],
        "odd": [
            (35, "Арбеково ближнее"),
            (10**9, "Арбеково дальнее"),
        ],
    },

    "ладожская": {
        "all": [
            (71, "Арбеково ближнее"),
            (10**9, "Арбеково дальнее"),
        ],
    },

    "победы": {
        "all": [
            (39, "Памятник Победы"),
            (10**9, "Арбеково ближнее"),
        ],
    },

    "суворова": {
        "all": [
            (150, "Центр"),
            (185, "Центр Суворовский"),
            (10**9, "Центр Глобус"),
        ],
    },

    "калинина": {
        "even": [
            (100, "Центр ПГУ"),
            (10**9, "Южная поляна"),
        ],
        "odd": [
            (97, "Центр ПГУ"),
            (10**9, "Южная поляна"),
        ],
    },
}


def get_street_house_rule(
    street_name: str,
    house: str | None,
) -> str:
    """
    Определяет район по специальному правилу
    улицы и номера дома.

    Возвращает пустую строку, если специального
    правила для данного адреса нет.
    """

    if not house:
        return ""

    rules = STREET_HOUSE_RULES.get(
        str(street_name).strip().lower()
    )

    if not rules:
        return ""

    house_text = str(house).strip()

    if not house_text.isdigit():
        return ""

    house_number = int(house_text)

    if "all" in rules:
        selected_rules = rules["all"]
    elif house_number % 2 == 0:
        selected_rules = rules.get("even", [])
    else:
        selected_rules = rules.get("odd", [])

    for max_house, district in selected_rules:
        if house_number <= max_house:
            return district

    return ""
