import requests
from bs4 import BeautifulSoup
import re


def parse_youla(url):

    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/120 Safari/537.36"
            )
        }

        r = requests.get(
            url,
            headers=headers,
            timeout=15
        )

        print("YOULA STATUS:", r.status_code)

        if r.status_code != 200:
            return "Не удалось открыть объявление Youla"

        soup = BeautifulSoup(r.text, "html.parser")

        title = "Название не найдено"
        price = "Цена не найдена"

        # Заголовок страницы
        if soup.title:
            title = soup.title.text.strip()

        # Весь текст страницы
        text = soup.get_text(" ", strip=True)

        # Ищем цену: 17 000 руб. или 17000 ₽
        price_match = re.search(
            r'(\d[\d\s]*)\s?(?:руб\.?|₽)',
            text + " " + title,
            re.IGNORECASE
     )

        if price_match:
            price = price_match.group(0)

        result = f"""
🏠 Youla объявление

📌 {title}

💰 {price}

🔗 Ссылка:
{url}
"""

        return result.strip()

    except Exception as e:
        print("YOULA ERROR:", e)
        return f"Ошибка парсера Youla: {e}"
