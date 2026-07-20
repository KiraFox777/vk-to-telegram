import requests
from bs4 import BeautifulSoup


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

        # пробуем найти заголовок
        if soup.title:
            title = soup.title.text.strip()

        # ищем текст с рублями
        text = soup.get_text(" ", strip=True)

        for word in text.split():
            if "₽" in word:
                price = word
                break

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
