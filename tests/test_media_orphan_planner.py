from datetime import datetime, timedelta, timezone

import pytest

from media_orphan_planner import plan_cloudru_orphan_candidates


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=45)
FRESH = NOW - timedelta(days=2)


class Cursor:
    def __init__(self, rows=(), error=None):
        self.rows = list(rows)
        self.error = error
        self.query = None

    def execute(self, query):
        self.query = query
        if self.error:
            raise self.error

    def fetchall(self):
        return self.rows


class Database:
    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = False

    def transaction(self):
        from contextlib import nullcontext
        return nullcontext()

    def cursor(self):
        from contextlib import nullcontext
        return nullcontext(self._cursor)

    def close(self):
        self.closed = True


class S3:
    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def list_objects_v2(self, **kwargs):
        self.calls.append(kwargs)
        return self.pages.pop(0)


def object_item(key, modified=OLD, size=123):
    return {"Key": key, "LastModified": modified, "Size": size}


def plan(s3, rows=()):
    return plan_cloudru_orphan_candidates(
        s3, bucket="private-media-bucket",
        connection=Database(Cursor(rows)), now=NOW,
    )


def test_media_assets_reference_excludes_object():
    s3 = S3([{"Contents": [object_item("media/a/asset.jpg")], "IsTruncated": False}])
    assert plan(s3, [("media/a/asset.jpg",)]) == []


def test_property_media_reference_excludes_object():
    s3 = S3([{"Contents": [object_item("media/b/property.jpg")], "IsTruncated": False}])
    assert plan(s3, [("media/b/property.jpg",)]) == []


def test_fresh_orphan_is_excluded():
    s3 = S3([{"Contents": [object_item("media/c/fresh.jpg", FRESH)], "IsTruncated": False}])
    assert plan(s3) == []


def test_old_orphan_is_reported_with_metadata_and_reason():
    s3 = S3([{"Contents": [object_item("media/d/orphan.jpg", size=456)], "IsTruncated": False}])
    candidates = plan(s3)
    assert candidates == [{
        "key": "media/d/orphan.jpg",
        "size": 456,
        "last_modified": OLD,
        "reason": "not_referenced_in_media_assets_or_property_media_and_older_than_grace_period",
    }]


def test_postgres_read_error_fails_instead_of_returning_candidates():
    s3 = S3([{"Contents": [object_item("media/e/orphan.jpg")], "IsTruncated": False}])
    db = Database(Cursor(error=RuntimeError("database unavailable")))
    with pytest.raises(RuntimeError, match="database unavailable"):
        plan_cloudru_orphan_candidates(
            s3, bucket="private-media-bucket", connection=db, now=NOW,
        )
    assert s3.calls == []


def test_s3_listing_pagination_is_fully_consumed():
    s3 = S3([
        {
            "Contents": [object_item("media/f/one.jpg")],
            "IsTruncated": True,
            "NextContinuationToken": "page-2",
        },
        {
            "Contents": [object_item("media/f/two.jpg")],
            "IsTruncated": False,
        },
    ])
    candidates = plan(s3)
    assert [item["key"] for item in candidates] == [
        "media/f/one.jpg", "media/f/two.jpg",
    ]
    assert s3.calls == [
        {"Bucket": "private-media-bucket", "Prefix": "media/"},
        {
            "Bucket": "private-media-bucket",
            "Prefix": "media/",
            "ContinuationToken": "page-2",
        },
    ]


def test_truncated_s3_page_without_next_token_fails_closed():
    s3 = S3([{"Contents": [], "IsTruncated": True}])
    with pytest.raises(RuntimeError, match="continuation token"):
        plan(s3)


def test_grace_period_must_be_explicitly_positive():
    s3 = S3([])
    with pytest.raises(ValueError, match="positive timedelta"):
        plan_cloudru_orphan_candidates(
            s3, bucket="private-media-bucket",
            connection=Database(Cursor()), grace_period=timedelta(0), now=NOW,
        )


def test_s3_listbucket_access_denied_propagates():
    class DeniedS3:
        def list_objects_v2(self, **kwargs):
            raise PermissionError("ListBucket access denied")

    with pytest.raises(PermissionError, match="ListBucket access denied"):
        plan(DeniedS3())


def test_default_grace_period_is_thirty_days():
    from media_orphan_planner import DEFAULT_ORPHAN_GRACE_PERIOD

    assert DEFAULT_ORPHAN_GRACE_PERIOD == timedelta(days=30)


@pytest.mark.parametrize(
    "page",
    [
        {"Contents": []},
        {"Contents": [], "IsTruncated": "false"},
        {"Contents": [], "IsTruncated": 0},
        {"Contents": None, "IsTruncated": False},
        {"Contents": [None], "IsTruncated": False},
    ],
)
def test_malformed_s3_page_structure_fails_closed(page):
    with pytest.raises(RuntimeError):
        plan(S3([page]))


@pytest.mark.parametrize("size", [None, "123", -1, True])
def test_missing_or_invalid_s3_object_size_fails_closed(size):
    item = {"Key": "media/g/object.jpg", "LastModified": OLD}
    if size is not None:
        item["Size"] = size
    with pytest.raises(RuntimeError, match="object size"):
        plan(S3([{"Contents": [item], "IsTruncated": False}]))


def test_repeated_continuation_token_fails_closed():
    s3 = S3([
        {
            "Contents": [],
            "IsTruncated": True,
            "NextContinuationToken": "token-a",
        },
        {
            "Contents": [],
            "IsTruncated": True,
            "NextContinuationToken": "token-a",
        },
    ])
    with pytest.raises(RuntimeError, match="repeated continuation token"):
        plan(s3)


def test_multi_token_pagination_cycle_fails_closed():
    s3 = S3([
        {
            "Contents": [],
            "IsTruncated": True,
            "NextContinuationToken": "token-a",
        },
        {
            "Contents": [],
            "IsTruncated": True,
            "NextContinuationToken": "token-b",
        },
        {
            "Contents": [],
            "IsTruncated": True,
            "NextContinuationToken": "token-a",
        },
    ])
    with pytest.raises(RuntimeError, match="repeated continuation token"):
        plan(s3)
