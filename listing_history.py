"""Successful listing history used for duplicate notices, never as a processing lock."""
from __future__ import annotations

from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from database import connect


def listing_identity(source_url: str) -> tuple[str, str]:
    """Return platform and stable host/path key; tracking query parameters are ignored."""
    parsed = urlsplit(str(source_url or "").strip())
    host = (parsed.hostname or "").lower().rstrip(".")
    if host == "avito.ru" or host.endswith(".avito.ru"):
        source = "avito"
    elif host == "cian.ru" or host.endswith(".cian.ru"):
        source = "cian"
    elif host == "youla.ru" or host.endswith(".youla.ru"):
        source = "youla"
    else:
        raise ValueError("Unsupported listing URL")
    path = (parsed.path or "/").rstrip("/") or "/"
    return source, f"{host}{path}"


def get_previous_success(source_url: str):
    """Return the latest successful processing timestamp, or None. Does not block new work."""
    source, key = listing_identity(source_url)
    with connect() as db:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT last_seen_at FROM processed_listings "
                "WHERE source = %s AND listing_key = %s",
                (source, key),
            )
            row = cursor.fetchone()
            return row[0] if row else None


def record_successful_processing(source_url: str, job_id: str | None = None) -> None:
    """Record only after photos/result were successfully delivered to the user."""
    source, key = listing_identity(source_url)
    with connect() as db:
        with db.transaction():
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO processed_listings
                        (source, listing_key, first_job_id, first_seen_at, last_seen_at)
                    VALUES (%s, %s, %s, NOW(), NOW())
                    ON CONFLICT (source, listing_key) DO UPDATE
                    SET last_seen_at = NOW(),
                        first_job_id = COALESCE(processed_listings.first_job_id, EXCLUDED.first_job_id)
                    """,
                    (source, key, job_id),
                )


def format_previous_notice(timestamp) -> str:
    """Format a previous successful processing date in Moscow local time."""
    if timestamp is None:
        return ""
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=ZoneInfo("UTC"))
    local = timestamp.astimezone(ZoneInfo("Europe/Moscow"))
    return (
        "ℹ️ Это объявление уже успешно обрабатывалось; последняя успешная обработка "
        f"({local:%d.%m.%Y в %H:%M} МСК). "
        "Но я всё равно обработаю ссылку заново и отправлю актуальные фотографии."
    )
