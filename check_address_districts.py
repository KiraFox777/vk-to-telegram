import csv
import re
import collections

p = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"

with open(p, encoding="utf-8-sig", newline="") as f:
    r = csv.DictReader(f)

    c = collections.defaultdict(collections.Counter)

    for x in r:
        address = re.sub(r"\s+", " ", x["address"].strip().lower())
        district = x["district"].strip()

        if address and district:
            c[address][district] += 1

n = 0

for address, districts in sorted(c.items()):
    if len(districts) > 1:
        print(
            address,
            "=>",
            " / ".join(f"{district}: {count}" for district, count in districts.most_common())
        )

        n += 1

        if n >= 100:
            break

print()
print("Показано спорных адресов:", n)
print("Всего уникальных адресов:", len(c))
