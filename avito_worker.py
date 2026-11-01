import os
import sys
import time
import base64
import requests
import logging
from pathlib import Path
from dotenv import load_dotenv
from avito_parser import parse_avito

load_dotenv()

sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')

RENDER_URL = os.getenv("RENDER_SERVICE_URL", "https://vk-to-telegram-1.onrender.com").rstrip("/")
WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()
POLL_SECONDS = int(os.getenv("AVITO_WORKER_POLL_SECONDS", "10"))


LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
transfer_logger = logging.getLogger("render_transfer")
transfer_logger.setLevel(logging.INFO)
transfer_logger.propagate = False
if not transfer_logger.handlers:
    handler = logging.FileHandler(LOG_DIR / "render_transfer.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    transfer_logger.addHandler(handler)

def post(path, payload=None):
    response = requests.post(
        f"{RENDER_URL}{path}",
        headers={"X-Local-Secret": WORKER_SECRET},
        json=payload or {},
        timeout=180,
    )
    response.raise_for_status()
    return response.json()

def main():
    if not WORKER_SECRET:
        raise SystemExit("LOCAL_SERVER_SECRET is missing from .env")

    print(f"Avito worker started. Render: {RENDER_URL}")

    while True:
        try:
            data = post("/worker/claim")
            job = data.get("job")

            if not job:
                time.sleep(POLL_SECONDS)
                continue

            job_id = job["id"]
            print("Processing job:", job_id)

            try:
                listing = parse_avito(job["url"])
                photos = []

                for photo in listing.get("photos", [])[:10]:
                    photo.seek(0)
                    photos.append(base64.b64encode(photo.read()).decode("ascii"))

                result = {
                    "title": listing.get("title", ""),
                    "price": listing.get("price", ""),
                    "description": listing.get("description", ""),
                    "address": listing.get("address", ""),
                    "district": listing.get("district", ""),
                    "latitude": listing.get("latitude", ""),
                    "longitude": listing.get("longitude", ""),
                    "url": listing.get("url", job["url"]),
                    "photos": photos,
                    "characteristics": listing.get("characteristics", []),
                    "rooms": listing.get("rooms", ""),
                    "area": listing.get("area", ""),
                    "kitchen_area": listing.get("kitchen_area", ""),
                    "living_area": listing.get("living_area", ""),
                    "floor": listing.get("floor", ""),
                    "total_floors": listing.get("total_floors", ""),
                }

                transfer_logger.info(
                    "SEND_START job_id=%s url=%r title=%r price=%r photos=%d description_len=%d",
                    job_id, result["url"], result["title"], result["price"],
                    len(photos), len(result["description"])
                )
                try:
                    post(f"/worker/complete/{job_id}", {"result": result})
                    transfer_logger.info("SEND_OK job_id=%s", job_id)
                except Exception:
                    transfer_logger.exception("SEND_ERROR job_id=%s", job_id)
                    raise
                print("Completed:", job_id)

            except Exception as exc:
                print("Job failed:", job_id, repr(exc))
                try:
                    post(f"/worker/fail/{job_id}", {"error": str(exc)})
                except Exception as report_exc:
                    print("Could not report failure:", repr(report_exc))

        except Exception as exc:
            print("Render connection error:", repr(exc))
            time.sleep(POLL_SECONDS)

if __name__ == "__main__":
    main()
