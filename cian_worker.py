"""Локальный Worker: забирает задания Циан с Render и парсит их локальным Chrome."""
import base64
import logging
import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

from cian_parser_playwright import parse_cian_listing

load_dotenv()

try:
    import sys
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if sys.stderr:
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except (AttributeError, OSError):
    pass

# ВАЖНО: по логам Telegram webhook и /worker/claim работают на
# vk-to-telegram-1.onrender.com. Worker должен обращаться к тому же
# экземпляру приложения, где webhook помещает задания в очередь.
RENDER_URL = os.getenv(
    "CIAN_RENDER_SERVICE_URL",
    "https://vk-to-telegram-1.onrender.com",
).rstrip("/")
WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()
POLL_SECONDS = int(os.getenv("CIAN_WORKER_POLL_SECONDS", "10"))

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("cian_worker")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    handler = logging.FileHandler(LOG_DIR / "cian_worker.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    )
    logger.addHandler(handler)


def post(path, payload=None):
    response = requests.post(
        f"{RENDER_URL}{path}",
        headers={"X-Local-Secret": WORKER_SECRET},
        json=payload or {},
        timeout=240,
    )
    response.raise_for_status()
    return response.json()


def main():
    if not WORKER_SECRET:
        raise SystemExit("LOCAL_SERVER_SECRET отсутствует в .env")

    print("Cian worker запущен.")
    print("Render:", RENDER_URL)
    print("Парсер будет открывать Chrome локально на этом компьютере.")

    while True:
        try:
            data = post("/cian-worker/claim")
            job = data.get("job")

            if not job:
                time.sleep(POLL_SECONDS)
                continue

            job_id = job["id"]
            print("Обрабатываю объявление:", job["url"])
            logger.info("JOB_START id=%s url=%s", job_id, job["url"])

            try:
                listing = parse_cian_listing(job["url"])
                photos = [
                    base64.b64encode(photo).decode("ascii")
                    for photo in listing.get("photos", [])[:20]
                ]

                result = {
                    "title": listing.get("title", ""),
                    "price": listing.get("price", ""),
                    "description": listing.get("description", ""),
                    "address": listing.get("address", ""),
                    "url": listing.get("url", job["url"]),
                    "images_count": listing.get("images_count", len(photos)),
                    "photos": photos,
                }

                logger.info(
                    "SEND_START job_id=%s title=%r price=%r photos=%d",
                    job_id,
                    result["title"],
                    result["price"],
                    len(photos),
                )
                post(
                    f"/cian-worker/complete/{job_id}",
                    {"result": result},
                )
                logger.info("SEND_OK job_id=%s", job_id)
                print("Готово:", job_id)

            except Exception as exc:
                logger.exception("JOB_FAILED id=%s", job_id)
                print("Ошибка объявления:", repr(exc))
                try:
                    post(
                        f"/cian-worker/fail/{job_id}",
                        {"error": str(exc)},
                    )
                except Exception:
                    logger.exception("FAIL_REPORT_ERROR id=%s", job_id)

        except Exception as exc:
            logger.exception("RENDER_CONNECTION_ERROR")
            print("Ошибка соединения с Render:", repr(exc))
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
