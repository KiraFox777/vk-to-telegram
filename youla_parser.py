import requests
from bs4 import BeautifulSoup


def parse_youla(url):
    headers = {
        "User-Agent": "Mozilla/5.0"
    }

    response = requests.get(url, headers=headers)

    if response.status_code != 200:
        return None

    soup = BeautifulSoup(response.text, "html.parser")

    return {
        "title": None,
        "price": None,
        "address": None,
        "description": None,
        "phone": None,
        "photos": []
    }
