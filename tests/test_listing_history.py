from datetime import datetime, timezone

import pytest

import listing_history


def test_listing_identity_ignores_query_and_trailing_slash():
    assert listing_history.listing_identity(
        "https://www.avito.ru/penza/kvartira/123?utm_source=telegram"
    ) == ("avito", "www.avito.ru/penza/kvartira/123")
    assert listing_history.listing_identity(
        "https://www.avito.ru/penza/kvartira/123/"
    ) == ("avito", "www.avito.ru/penza/kvartira/123")


@pytest.mark.parametrize(
    "url,source",
    [
        ("https://youla.ru/item/123", "youla"),
        ("https://www.cian.ru/rent/flat/123/", "cian"),
        ("https://www.avito.ru/item/123", "avito"),
    ],
)
def test_listing_identity_supports_all_three_platforms(url, source):
    assert listing_history.listing_identity(url)[0] == source


def test_listing_identity_rejects_unknown_hosts():
    with pytest.raises(ValueError, match="Unsupported"):
        listing_history.listing_identity("https://example.com/listing/1")


class FakeCursor:
    def __init__(self, row=None):
        self.row = row
        self.query = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=()):
        self.query = " ".join(query.split())
        self.params = params

    def fetchone(self):
        return self.row


class FakeDB:
    def __init__(self, cursor):
        self._cursor = cursor
        self.transaction_called = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        from contextlib import nullcontext
        self.transaction_called = True
        return nullcontext()

    def cursor(self):
        return self._cursor


def test_get_previous_success_returns_latest_success_timestamp(monkeypatch):
    expected = datetime(2026, 11, 17, 10, 30, tzinfo=timezone.utc)
    cursor = FakeCursor((expected,))
    monkeypatch.setattr(listing_history, "connect", lambda: FakeDB(cursor))

    assert listing_history.get_previous_success("https://www.avito.ru/item/123") == expected
    assert "SELECT last_seen_at FROM processed_listings" in cursor.query
    assert cursor.params == ("avito", "www.avito.ru/item/123")


def test_get_previous_success_returns_none_for_new_listing(monkeypatch):
    cursor = FakeCursor(None)
    monkeypatch.setattr(listing_history, "connect", lambda: FakeDB(cursor))
    assert listing_history.get_previous_success("https://www.cian.ru/flat/123") is None


def test_record_successful_processing_upserts_only_successful_history(monkeypatch):
    cursor = FakeCursor()
    db = FakeDB(cursor)
    monkeypatch.setattr(listing_history, "connect", lambda: db)

    listing_history.record_successful_processing(
        "https://youla.ru/item/123?ref=chat", "job-123"
    )

    assert db.transaction_called
    assert "INSERT INTO processed_listings" in cursor.query
    assert "ON CONFLICT (source, listing_key) DO UPDATE" in cursor.query
    assert "last_seen_at = NOW()" in cursor.query
    assert cursor.params == ("youla", "youla.ru/item/123", "job-123")


def test_notice_is_empty_for_never_processed_listing():
    assert listing_history.format_previous_notice(None) == ""


def test_notice_includes_previous_date_and_says_it_will_process_again():
    timestamp = datetime(2026, 11, 17, 10, 30, tzinfo=timezone.utc)
    notice = listing_history.format_previous_notice(timestamp)
    assert "17.11.2026 в 13:30 МСК" in notice
    assert "обработаю ссылку заново" in notice
