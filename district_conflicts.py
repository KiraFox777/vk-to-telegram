import csv
import re
import collections

p = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"

data = collections.defaultdict(collections.Counter)

with open(p, encoding="utf-8-sig", newline="") as f:
    r = csv.DictReader(f)

    for x in r:
        address = re.sub(r"\s+", " ", x["address"].strip().lower())
        district = x["district"].strip()

        if address and district:
            data[address][district] += 1

n = 0

for address, districts in sorted(data.items()):
    if len(districts) > 1:
        items = districts.most_common()

        print()
        print("=" * 70)
        print(address)

        for district, count in items:
            print(f"  {count:4}  {district}")

        main_count = items[0][1]
        second_count = items[1][1]

        print(f"  >>> соотношение: {main_count}:{second_count}")

        n += 1

print()
print("=" * 70)
print("Всего спорных адресов:", n)
print("Всего уникальных адресов:", len(data))
