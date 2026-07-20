import requests
from bs4 import BeautifulSoup


def parse_youla(url):
    headers = {
        "User-Agent": "Mozilla/5.0"
    }

    response = requests.get(url, headers=headers)

    print(response.status_code)

    if response.status_code != 200:
        return None

    soup = BeautifulSoup(response.text, "html.parser")

    title = soup.title.text if soup.title else "Нет названия"

    return {
        "title": title,
        "html": response.text[:500]
    }
