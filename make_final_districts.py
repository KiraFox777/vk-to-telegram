import csv
import json
import re
import collections

CSV_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"
DISTRICTS_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\districts.json"
OUT_PATH = r"D:\ВАЖНОЕ\База Базы данных\All\address_districts_final.json"

# Районы, которые считаем близкими/связанными.
# Для них второй район сохраняем даже при небольшом количестве записей.
RELATED_GROUPS = [
    {"_arbek_near_", "_arbek_far_", "_arbek_zapr_"},
    {"_center_", "_suvorovsk_centr_"},
    {"_8mart_", "_pamyatnik_pobedi_", "_buratino_"},
    {"_politeh_", "_uzhn_pol_"},
    {"_ternovk_", "_tern_hidrostroy_", "_tern_sputnik_"},
    {"_gpz24_", "_majak_"},
    {"_okrujhnaya_", "_horizont_", "_teplichn_"},
]

with open(DISTRICTS_PATH, encoding="utf-8") as f:
    district_names = json.load(f)

data = collections.defaultdict(collections.Counter)

with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)

    for row in reader:
        address = re.sub(
            r"\s+",
            " ",
            row["address"].strip().lower()
        )

        district = row["district"].strip()

        if address and district:
            data[address][district] += 1


def same_group(a, b):
    for group in RELATED_GROUPS:
        if a in group and b in group:
            return True
    return False


result = {}

for address, districts in data.items():
    items = districts.most_common()

    if not items:
        continue

    main_district, main_count = items[0]

    selected = [main_district]

    for district, count in items[1:]:
        # Если район связан с основным — сохраняем.
        if same_group(main_district, district):
            selected.append(district)
            continue

        # Если второй район достаточно заметный — сохраняем.
        # Не берём одиночный шум при большом основном районе.
        if count >= 2 and count / main_count >= 0.25:
            selected.append(district)
            continue

        # При равенстве данных сохраняем оба.
        if count == main_count:
            selected.append(district)

    result[address] = [
        district_names.get(district, district)
        for district in selected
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
print("ПРИМЕРЫ:")

examples = [
    "ладожская 63",
    "проспект победы 115",
    "проспект победы 21",
    "проспект строителей 134",
    "пролетарская 24",
    "радужная 10",
    "суворова 155",
    "тамбовская 9",
]

for address in examples:
    if address in result:
        print(address, "=>", " ".join(result[address]))
