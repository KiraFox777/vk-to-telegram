import csv
import collections

p = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"

data = collections.defaultdict(collections.Counter)

with open(p, encoding="utf-8-sig", newline="") as f:
    r = csv.DictReader(f)

    for x in r:
        district = x["district"].strip()
        address = x["address"].strip()

        if district and address:
            data[district][address] += 1

for district in sorted(data):
    print()
    print("=" * 70)
    print(district, "— записей:", sum(data[district].values()))
    print("-" * 70)

    for address, count in data[district].most_common(10):
        print(f"{count:4}  {address}")
