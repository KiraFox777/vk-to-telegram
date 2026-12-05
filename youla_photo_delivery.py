"""Bounded-memory Youla photo delivery to Telegram.

Downloads are streamed one at a time to a short-lived temporary directory.
The directory is removed as soon as the Telegram request completes.
"""
import json
import os
import tempfile
from urllib.parse import urlparse

import requests


MAX_PHOTOS = 10
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 40 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024
DOWNLOAD_TIMEOUT = (5, 15)
UPLOAD_TIMEOUT = (10, 90)


def _download_photo(session, photo_url, target_path, remaining_total):
    parsed = urlparse(str(photo_url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Photo URL must be an absolute HTTPS URL")

    total = 0
    with session.get(
        photo_url,
        stream=True,
        timeout=DOWNLOAD_TIMEOUT,
        headers={"User-Agent": "Mozilla/5.0"},
    ) as response:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
        if not content_type.startswith("image/"):
            raise ValueError("Photo URL did not return an image")

        declared_length = response.headers.get("Content-Length")
        if declared_length:
            try:
                declared_length = int(declared_length)
            except (TypeError, ValueError):
                declared_length = None
            if declared_length is not None and (
                declared_length > MAX_PHOTO_BYTES or declared_length > remaining_total
            ):
                raise ValueError("Photo exceeds configured size limit")

        with open(target_path, "wb") as target:
            for chunk in response.iter_content(chunk_size=DOWNLOAD_CHUNK_BYTES):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_PHOTO_BYTES or total > remaining_total:
                    raise ValueError("Photo exceeds configured size limit")
                target.write(chunk)

    if total == 0:
        raise ValueError("Downloaded photo is empty")
    return total


def send_youla_photos(chat_id, photos, caption, bot_token, session=requests):
    """Send available photos as Telegram uploads, or text when none can be uploaded.

    Explicit Telegram rejection permits one text fallback. Ambiguous upload outcomes
    are returned unchanged to avoid duplicate messages.
    """
    text_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    upload_url = f"https://api.telegram.org/bot{bot_token}/sendMediaGroup"
    photo_url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    selected = list(photos or [])[:MAX_PHOTOS]

    def send_text():
        return session.post(
            text_url,
            json={"chat_id": chat_id, "text": caption[:4096], "parse_mode": "HTML"},
            timeout=UPLOAD_TIMEOUT,
        )

    if not selected:
        return send_text()

    try:
        with tempfile.TemporaryDirectory(prefix="youla-tg-") as temp_dir:
            downloaded = []
            total_bytes = 0

            for index, photo_url_value in enumerate(selected):
                path = os.path.join(temp_dir, f"photo-{index}.img")
                try:
                    size = _download_photo(
                        session, photo_url_value, path, MAX_TOTAL_BYTES - total_bytes
                    )
                except Exception as exc:
                    print(f"YOULA PHOTO DOWNLOAD SKIPPED #{index + 1}: {exc!r}")
                    try:
                        os.unlink(path)
                    except FileNotFoundError:
                        pass
                    continue

                total_bytes += size
                downloaded.append((path, f"photo{len(downloaded)}"))

            if not downloaded:
                print("YOULA PHOTO DOWNLOAD: no usable photos; sending text")
                return send_text()

            if len(downloaded) == 1:
                path, _ = downloaded[0]
                with open(path, "rb") as photo_file:
                    response = session.post(
                        photo_url,
                        data={"chat_id": chat_id, "caption": caption[:1024],
                              "parse_mode": "HTML"},
                        files={"photo": ("photo.jpg", photo_file, "application/octet-stream")},
                        timeout=UPLOAD_TIMEOUT,
                    )
            else:
                media = []
                files = {}
                opened = []
                try:
                    for index, (path, field_name) in enumerate(downloaded):
                        handle = open(path, "rb")
                        opened.append(handle)
                        files[field_name] = (
                            f"photo-{index}.jpg", handle, "application/octet-stream"
                        )
                        item = {"type": "photo", "media": f"attach://{field_name}"}
                        if index == 0:
                            item["caption"] = caption[:1024]
                            item["parse_mode"] = "HTML"
                        media.append(item)

                    response = session.post(
                        upload_url,
                        data={"chat_id": chat_id, "media": json.dumps(media)},
                        files=files,
                        timeout=UPLOAD_TIMEOUT,
                    )
                finally:
                    for handle in opened:
                        handle.close()

        # Temporary files are now removed, including on Telegram API errors.
        try:
            payload = response.json()
        except (ValueError, AttributeError):
            payload = None

        if isinstance(payload, dict) and payload.get("ok") is False:
            print("YOULA TELEGRAM PHOTO UPLOAD REJECTED; one text fallback")
            return send_text()

        return response

    except requests.exceptions.ConnectTimeout:
        print("YOULA PHOTO UPLOAD CONNECT TIMEOUT; safe single text fallback")
        return send_text()
