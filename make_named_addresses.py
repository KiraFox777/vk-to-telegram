import json

address_file = r"D:\ВАЖНОЕ\База Базы данных\All\address_districts.json"
district_file = r"D:\ВАЖНОЕ\База Базы данных\All\districts.json"
out_file = r"D:\ВАЖНОЕ\База Базы данных\All\address_districts_named.json"

with open(address_file, encoding="utf-8") as f:
    addresses = json.load(f)

with open(district_file, encoding="utf-8") as f:
    districts = json.load(f)

result = {}

for address, district_list in addresses.items():
    result[address] = [
        districts.get(district, district)
        for district in district_list
    ]

with open(out_file, "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)

print("Готово:", out_file)
print("Адресов:", len(result))
