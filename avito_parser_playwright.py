import re
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright


def fetch_avito_page(url):
    print("=" * 60)
    print("AVITO PLAYWRIGHT")
    print("=" * 60)
    print("URL:", url)

    with sync_playwright() as p:
        print("Открываем страницу...")

        browser = p.chromium.launch(
            headless=True,
        )

        context = browser.new_context(
            locale="ru-RU",
            viewport={
                "width": 1365,
                "height": 900,
            },
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/151.0.0.0 Safari/537.36"
            ),
        )

        page = context.new_page()

        response = page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=60000,
        )

        if response is not None and response.status == 429:
            browser.close()
            raise RuntimeError("Avito returned HTTP 429: access temporarily restricted.")

        print(
            "Первичный STATUS:",
            response.status if response else None
        )

        print(
            "Первичный TITLE:",
            page.title()
        )

        print()
        print("Ждём загрузку объявления...")

        for i in range(12):
            page.wait_for_timeout(1000)

            title = page.title()

            print(
                f"{i + 1:02d} сек. | {title}"
            )

            if (
                "Авито (" in title
                or "Авито |" in title
            ):
                break

        page.wait_for_timeout(2000)

        html = page.content()

        final_title = page.title()
        final_url = page.url

        print()
        print("TITLE:", final_title)
        print("URL:", final_url)
        print("HTML LENGTH:", len(html))

        with open(
            "avito_page.html",
            "w",
            encoding="utf-8",
        ) as f:
            f.write(html)

        print("HTML сохранён: avito_page.html")

        page.screenshot(
            path="avito_page.png",
            full_page=True,
        )

        print("Скриншот сохранён: avito_page.png")

        browser.close()

    return html, final_title, final_url


def extract_geo(html):
    """
    Получаем адрес, район и координаты
    из блока данных Avito.
    """

    print()
    print("=" * 60)
    print("ПОИСК GEO")
    print("=" * 60)

    # Ищем адрес непосредственно по ключу "address"
    address_match = re.search(
        r'\\"geo\\":\{.*?\\"address\\":\\"(.*?)\\"',
        html,
        re.DOTALL,
    )

    if not address_match:
        # Второй вариант — HTML может содержать обычные кавычки
        address_match = re.search(
            r'"geo"\s*:\s*\{.*?"address"\s*:\s*"([^"]+)"',
            html,
            re.DOTALL,
        )

    if address_match:
        address = address_match.group(1)
    else:
        address = ""

    # Район
    district_match = re.search(
        r'\\"references\\":\[\{.*?\\"content\\":\\"(.*?)\\"',
        html,
        re.DOTALL,
    )

    if not district_match:
        district_match = re.search(
            r'"references"\s*:\s*\[.*?"content"\s*:\s*"([^"]+)"',
            html,
            re.DOTALL,
        )

    if district_match:
        district = district_match.group(1)
    else:
        district = ""

    # Координаты
    coords_match = re.search(
        r'\\"coords\\":\{.*?'
        r'\\"lat\\":([0-9.-]+).*?'
        r'\\"lng\\":([0-9.-]+)',
        html,
        re.DOTALL,
    )

    if not coords_match:
        coords_match = re.search(
            r'"coords"\s*:\s*\{.*?'
            r'"lat"\s*:\s*([0-9.-]+).*?'
            r'"lng"\s*:\s*([0-9.-]+)',
            html,
            re.DOTALL,
        )

    if coords_match:
        lat = coords_match.group(1)
        lng = coords_match.group(2)
    else:
        lat = ""
        lng = ""

    print("ADDRESS:", address)
    print("DISTRICT:", district)
    print("LAT:", lat)
    print("LNG:", lng)

    return {
        "address": address,
        "district": district,
        "lat": lat,
        "lng": lng,
    }


def extract_data(html, page_title):
    soup = BeautifulSoup(
        html,
        "html.parser",
    )

    # --------------------------------------------------
    # TITLE
    # --------------------------------------------------

    title = ""

    og_title = soup.find(
        "meta",
        attrs={"property": "og:title"},
    )

    if og_title:
        title = og_title.get("content", "").strip()

    if not title:
        title = page_title

    # --------------------------------------------------
    # DESCRIPTION
    # --------------------------------------------------

    description = ""

    og_description = soup.find(
        "meta",
        attrs={"property": "og:description"},
    )

    if og_description:
        description = og_description.get(
            "content",
            "",
        ).strip()

    if not description:
        meta_description = soup.find(
            "meta",
            attrs={"name": "description"},
        )

        if meta_description:
            description = meta_description.get(
                "content",
                "",
            ).strip()

    # --------------------------------------------------
    # PRICE
    # --------------------------------------------------

        # ЦЕНА
    price = ""

    price_meta = soup.find("meta", attrs={"property": "product:price:amount"})

    if price_meta:
        raw_price = price_meta.get("content", "").strip()

        if raw_price:
            try:
                price_number = int(float(raw_price))
                price = f"{price_number:,}".replace(",", " ") + " ₽"
            except ValueError:
                price = raw_price

    # --------------------------------------------------
    # PHOTOS
    # --------------------------------------------------

        
    photos = []

    for img in soup.find_all("img"):
        for attr in ("src", "data-src"):
            src = img.get(attr)

            if not src:
                continue

            if "img.avito.st" not in src:
                continue

            # Убираем HTML-экранирование
            src = src.replace("&quot;", "")
            src = src.replace(");", "")
            src = src.strip()

            # Только уникальные фотографии
            if src not in photos:
                photos.append(src)

    # На всякий случай ограничиваем количество
    photos = photos[:20]

    # --------------------------------------------------
    # GEO
    # --------------------------------------------------

    geo = extract_geo(html)

    return {
        "title": title,
        "price": price,
        "description": description,
        "address": geo["address"],
        "district": geo["district"],
        "lat": geo["lat"],
        "lng": geo["lng"],
        "photos": photos,
    }


def main():

    print()
    print("=" * 60)
    print("AVITO PARSER")
    print("=" * 60)

    url = input(
        "Вставь ссылку на объявление Avito:\n"
    ).strip()

    if not url:
        print("Ссылка не указана.")
        return

    # --------------------------------------------------
    # ЗАГРУЗКА СТРАНИЦЫ
    # --------------------------------------------------

    html, page_title, final_url = (
        fetch_avito_page(url)
    )

    # --------------------------------------------------
    # РАЗБОР
    # --------------------------------------------------

    data = extract_data(
        html,
        page_title,
    )

    # URL
    data["url"] = final_url

    # --------------------------------------------------
    # РЕЗУЛЬТАТ
    # --------------------------------------------------

    print()
    print("=" * 60)
    print("РЕЗУЛЬТАТ")
    print("=" * 60)

    print()
    print("TITLE:")
    print(data["title"])

    print()
    print("PRICE:")
    print(data["price"])

    print()
    print("DESCRIPTION:")
    print(data["description"])

    print()
    print("ADDRESS:")
    print(data["address"])

    print()
    print("DISTRICT:")
    print(data["district"])

    print()
    print("COORDINATES:")
    print(
        data["lat"],
        data["lng"],
    )

    print()
    print("IMAGES:", len(data["photos"]))

    for i, photo in enumerate(
        data["photos"],
        1,
    ):
        print(f"{i}. {photo}")

    print()
    print("URL:")
    print(data["url"])

    print()
    print("=" * 60)
    print("ГОТОВО")
    print("=" * 60)


if __name__ == "__main__":
    main()