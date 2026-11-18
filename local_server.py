
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, request

from avito_parser import parse_avito


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

LOCAL_SERVER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()

app = Flask(__name__)


class _HealthCheckLogFilter(logging.Filter):
    """Не выводит периодические успешные запросы мониторинга /health."""

    def filter(self, record):
        message = record.getMessage()
        return not ('"GET /health ' in message or '"HEAD /health ' in message)


logging.getLogger("werkzeug").addFilter(_HealthCheckLogFilter())


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "server": "home"
    })


@app.get("/test-avito")
def test_avito():
    if not LOCAL_SERVER_SECRET:
        return jsonify({
            "status": "error",
            "message": "LOCAL_SERVER_SECRET не настроен"
        }), 503

    supplied_secret = request.headers.get("X-Local-Secret", "")
    if supplied_secret != LOCAL_SERVER_SECRET:
        return jsonify({
            "status": "error",
            "message": "Unauthorized"
        }), 401

    url = request.args.get("url", "").strip()

    if not url:
        return jsonify({
            "status": "error",
            "message": "Не передан параметр url"
        }), 400

    if not url.startswith(("https://www.avito.ru/", "https://avito.ru/")):
        return jsonify({
            "status": "error",
            "message": "Разрешены только ссылки Avito"
        }), 400

    try:
        print()
        print("=" * 60)
        print("LOCAL SERVER → AVITO PARSER")
        print("=" * 60)
        print("URL:", url)

        data = parse_avito(url)

        return jsonify({
            "status": "ok",
            "title": data.get("title", ""),
            "price": data.get("price", ""),
            "description": data.get("description", ""),
            "address": data.get("address", ""),
            "latitude": data.get("latitude", ""),
            "longitude": data.get("longitude", ""),
            "photos_count": len(data.get("photos", [])),
            "url": data.get("url", ""),
        })

    except Exception as e:
        print("ОШИБКА:", e)
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5050,
        debug=False
    )
