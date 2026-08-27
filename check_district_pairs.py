import csv
import re
import collections

p = r"D:\ВАЖНОЕ\База Базы данных\All\export_house_2017_07_12_14_30_00.csv"

with open(p, encoding="utf-8-sig", newline="") as f:
    r = csv.DictReader(f)
    addresses = collections.defaultdict(collections.Counter)

    for x in r:
        address = re.sub(r"\s+", " ", x["address"].strip().lower())
        district = x["district"].strip()

        if address and district:
            addresses[address][district] += 1

pairs = collections.Counter()

for address, districts in addresses.items():
    names = sorted(districts)

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a = names[i]
            b = names[j]
            pairs[(a, b)] += 1

print()
print("ПЕРЕСЕЧЕНИЯ РАЙОНОВ НА ОДНИХ АДРЕСАХ")
print("=" * 70)

for (a, b), count in pairs.most_common():
    print(f"{count:4}  {a:25} <-> {b}")

print()
print("Всего пар районов:", len(pairs))
