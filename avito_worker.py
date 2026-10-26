import os
import time
import base64
import requests
from dotenv import load_dotenv
from avito_parser import parse_avito

load_dotenv()

RENDER_URL = os.getenv("RENDER_SERVICE_URL", "https://vk-to-telegram-1.onrender.com").rstrip("/")
WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()
POLL_SECONDS = int(os.getenv("AVITO_WORKER_POLL_SECONDS", "10"))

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
                }

                post(f"/worker/complete/{job_id}", {"result": result})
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
