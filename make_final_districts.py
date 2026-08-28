import csv
import json
import re
import collections

CSV_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"
DISTRICTS_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\districts.json"
OUT_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\address_districts_final.json"

DISTRICT_ALIASES = {
    "Арбеково": "Арбеково ближнее",
    "Политех": "ПГУ",
    "Политехнический": "ПГУ",
    "Терновский гидрострой": "Терновка",
    "ГПЗ": "ГПЗ-24",
}

with open(DISTRICTS_PATH, encoding="utf-8") as f:
    district_names = json.load(f)

data = collections.defaultdict(collections.Counter)

with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)

    for row in reader:
        address = re.sub(
            r"\s+",
            " ",
            row.get("address", "").strip().lower()
        )

        district = row.get("district", "").strip()

        if address and district:
            district = DISTRICT_ALIASES.get(
                district,
                district
            )
            data[address][district] += 1


def normalize_address(address):
    address = address.lower().strip()
    address = re.sub(r"\s+", " ", address)

    address = re.sub(
        r"^пр-т строителей\b",
        "проспект строителей",
        address
    )

    address = re.sub(
        r"^пр строителей\b",
        "проспект строителей",
        address
    )

    return address


ARBEKOVO_NEAR = {
    "ладожская 63",
    "ладожская 45",
    "ладожская 43",
    "ладожская 35",
    "ладожская 37",
    "ладожская 19",
    "ладожская 51",
    "ладожская 13",

    "проспект строителей 69",
    "проспект строителей 84",
    "проспект строителей 67",
    "проспект строителей 83",
    "проспект строителей 21",
    "проспект строителей 70",
    "проспект строителей 71",
    "проспект строителей 51",
    "проспект строителей 35",
    "проспект строителей 64",
    "проспект строителей 88",
    "проспект строителей 48",
    "проспект строителей 76",
    "проспект строителей 52",
    "проспект строителей 98",
    "проспект строителей 64а",
    "проспект строителей 66",
    "проспект строителей 89",
    "проспект строителей 57",
    "проспект строителей 73",
    "проспект строителей 87",
    "проспект строителей 13",
    "проспект строителей 31",

    "собинова 4",
    "собинова 14",
    "собинова 5",

    "лядова 36",
    "лядова 46",

    "проспект победы 111",
    "проспект победы 84",
    "проспект победы 91",
    "проспект победы 128",
    "проспект победы 115",

    "рахманинова 34",
    "онежская 9",
    "минская 3",
}


ARBEKOVO_FAR = {
    "проспект строителей 134",
    "проспект строителей 148",
    "проспект строителей 154",
    "проспект строителей 144",
    "проспект строителей 150",
    "проспект строителей 156а",
    "проспект строителей 160",

    "ладожская 117",
    "ладожская 109",
    "ладожская 135",
    "ладожская 133",
    "ладожская 133а",
    "ладожская 113",
    "ладожская 123",
    "ладожская 95",
    "ладожская 115",
    "ладожская 87",
    "ладожская 105",
    "ладожская 129а",

    "лядова 2",
    "лядова 40",
    "лядова 40а",
    "лядова 44",
    "лядова 58",
    "лядова 60",
    "лядова 64",
}


def manual_district(address):
    address = normalize_address(address)

    if address == "кижеватова 4":
        return ["Совхоз-техникум"]

    if address.startswith("красная "):
        return ["ПГУ"]

    if address.startswith("тамбовская "):
        return ["ПГУ"]

    if address.startswith("тарханова "):
        return ["Маяк"]

    if address.startswith("фабричная "):
        return ["Маяк"]

    if address.startswith("новоказанская "):
        return ["ГПЗ-24"]

    if address.startswith("ново-казанская "):
        return ["ГПЗ-24"]

    if address.startswith("семейная "):
        return ["Терновка"]

    if address.startswith("пушанина "):
        return ["Терновка"]

    if address.startswith("электрический проезд "):
        return ["Терновка"]

    if address.startswith("экспериментальная "):
        return ["Терновка"]

    if address.startswith("плеханова "):
        return ["Центр"]

    if address.startswith("ставского "):
        return ["Центр"]

    if address.startswith("ворошилова "):
        return ["Центр"]

    if address in {
        "фурманова 3",
        "фурманова 7",
        "карпинского 35",
        "карпинского 37",
        "карпинского 48",
        "карпинского 10а",
        "карпинского 15а",
    }:
        return ["8 Марта"]

    if address in {
        "островского 14",
        "островского 2",
        "островского 10",
        "островского 1",
        "проспект победы 26",
        "проспект победы 12а",
        "карпинского 1",
    }:
        return ["Памятник Победы"]

    if address.startswith("набережная реки суры "):
        return ["Автовокзал"]

    if address == "дзержинского 35":
        return ["Автовокзал"]

    if address == "пролетарская 24":
        return ["Автовокзал"]

    if address == "каракозова 16":
        return ["КПД"]

    if address == "инсарская 1а":
        return ["Пенза-3"]

    if address.startswith("тепличная "):
        return ["Тепличный"]

    arb_zastava_streets = {
        "яшиной",
        "65-летия победы",
        "генерала глазунова",
        "бутузова",
        "селиверстова",
        "побочинская",
        "сперанского",
        "татишева",
    }

    for street in arb_zastava_streets:
        if address.startswith(street + " "):
            return ["Арбековская застава"]

    if address in ARBEKOVO_NEAR:
        return ["Арбеково ближнее"]

    if address in ARBEKOVO_FAR:
        return ["Арбеково дальнее"]

    if address in {
        "бакунина 139",
        "бекешская 4",
        "бекешская 8",
        "калинина 4",
        "гоголя 26",
        "гоголя 5",
        "чехова 16",
        "советская 2",
        "куйбышева 10а",
    }:
        return ["ПГУ"]

    if address in {
        "суворова 155",
        "суворова 157",
        "суворова 143",
        "суворова 147",
        "суворова 159",
        "суворова 161",
        "суворова 168",
        "суворова 170",
        "суворова 152",
        "суворова 164",
        "коммунистическая 41б",
        "коммунистическая 40а",
        "коммунистическая 27",
        "коммунистическая 42",
        "коммунистическая 15",
    }:
        return ["Суворовский центр"]

    if address in {
        "суворова 190",
        "суворова 174",
        "суворова 180",
    }:
        return ["Глобус центр"]

    if address == "маршала крылова 13":
        return ["Западная поляна ПГУ"]

    if address == "военный городок 164":
        return ["Западная поляна"]

    if address == "ленина":
        return [
            "Памятник Победы",
            "Заводской",
        ]

    if address.startswith("ленина "):
        return [
            "Памятник Победы",
            "Заводской",
        ]

    return None


result = {}

for address, districts in data.items():

    manual = manual_district(address)

    if manual:
        result[address] = manual
        continue

    items = districts.most_common()

    if not items:
        continue

    main_district, main_count = items[0]

    result[address] = [
        district_names.get(
            main_district,
            main_district
        )
    ]


with open(OUT_PATH, "w", encoding="utf-8") as f:
    json.dump(
        result,
        f,
        ensure_ascii=False,
        indent=2
    )


print("Готово:", OUT_PATH)
print("Адресов:", len(result))
print()

examples = [
    "ладожская 63",
    "проспект победы 115",
    "проспект победы 21",
    "проспект строителей 134",
    "пролетарская 24",
    "радужная 10",
    "суворова 155",
    "суворова 190",
    "суворова 174",
    "суворова 180",
    "тамбовская 9",
    "карпинского 15а",
    "карпинского 1",
    "маршала крылова 13",
    "военный городок 164",
    "кижеватова 4",
]

for address in examples:
    address = normalize_address(address)

    if address in result:
        print(
            address,
            "=>",
            " / ".join(result[address])
        )
