"""Read-only planner for identifying aged, unreferenced Cloud.ru media objects.

This module never deletes objects. PostgreSQL and S3 listing failures propagate so
an incomplete inventory can never be mistaken for proof that an object is orphaned.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from database import connect


DEFAULT_ORPHAN_GRACE_PERIOD = timedelta(days=30)
MEDIA_OBJECT_PREFIX = "media/"


def _load_referenced_storage_keys(connection) -> set[str]:
    """Read every persisted reference, including property-level attachments."""
    with connection.transaction():
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT storage_key
                FROM media_assets
                WHERE storage_key IS NOT NULL AND storage_key <> ''
                UNION
                SELECT storage_key
                FROM property_media
                WHERE storage_key IS NOT NULL AND storage_key <> ''
                """
            )
            return {str(row[0]) for row in cursor.fetchall()}


def _list_media_objects(s3_client: Any, *, bucket: str, prefix: str) -> list[dict]:
    """Read every page from ListObjectsV2; malformed responses fail closed."""
    objects = []
    continuation_token = None
    seen_tokens = set()
    while True:
        params = {"Bucket": bucket, "Prefix": prefix}
        if continuation_token is not None:
            params["ContinuationToken"] = continuation_token
        page = s3_client.list_objects_v2(**params)
        if not isinstance(page, dict):
            raise RuntimeError("S3 ListObjectsV2 returned a non-object response")
        is_truncated = page.get("IsTruncated")
        if type(is_truncated) is not bool:
            raise RuntimeError("S3 ListObjectsV2 response has invalid IsTruncated")
        contents = page.get("Contents")
        if not isinstance(contents, list):
            raise RuntimeError("S3 ListObjectsV2 response has invalid Contents")
        if any(not isinstance(item, dict) for item in contents):
            raise RuntimeError("S3 ListObjectsV2 Contents contains an invalid object entry")
        objects.extend(contents)
        if not is_truncated:
            return objects
        next_token = page.get("NextContinuationToken")
        if not isinstance(next_token, str) or not next_token:
            raise RuntimeError("S3 returned a truncated page without a valid continuation token")
        if next_token in seen_tokens:
            raise RuntimeError("S3 returned a repeated continuation token")
        seen_tokens.add(next_token)
        continuation_token = next_token


def plan_cloudru_orphan_candidates(
    s3_client: Any,
    *,
    bucket: str,
    connection=None,
    grace_period: timedelta = DEFAULT_ORPHAN_GRACE_PERIOD,
    now: datetime | None = None,
    prefix: str = MEDIA_OBJECT_PREFIX,
) -> list[dict]:
    """Return old unreferenced media objects for human review; never performs writes.

    A 30-day default grace period deliberately exceeds the media job's maximum
    one-hour lease and its bounded retry lifecycle. It also tolerates delayed
    completion/reconciliation and clock/visibility delays. Callers may explicitly
    choose a longer period; non-positive or non-timedelta values are rejected.
    """
    if not isinstance(grace_period, timedelta) or grace_period <= timedelta(0):
        raise ValueError("grace_period must be a positive timedelta")
    if not isinstance(bucket, str) or not bucket.strip():
        raise ValueError("bucket is required")
    if not isinstance(prefix, str) or not prefix.startswith(MEDIA_OBJECT_PREFIX):
        raise ValueError("prefix must be within the media/ namespace")

    reference_time = now or datetime.now(timezone.utc)
    if reference_time.tzinfo is None or reference_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    cutoff = reference_time - grace_period

    own_connection = connection is None
    db = connection or connect()
    try:
        # A PostgreSQL exception is intentionally not caught: without a complete
        # reference inventory, no object can safely be labelled unreferenced.
        referenced_keys = _load_referenced_storage_keys(db)
    finally:
        if own_connection:
            db.close()

    # ListBucket denial, network failures, malformed pagination and other S3
    # errors intentionally propagate. An incomplete listing is not an inventory.
    objects = _list_media_objects(s3_client, bucket=bucket, prefix=prefix)
    candidates = []
    for item in objects:
        key = item.get("Key")
        if not isinstance(key, str) or not key.startswith(prefix):
            raise RuntimeError("S3 object listing contains an invalid object key")
        size = item.get("Size")
        if type(size) is not int or size < 0:
            raise RuntimeError("S3 object listing contains an invalid object size")
        last_modified = item.get("LastModified")
        if not isinstance(last_modified, datetime):
            raise RuntimeError("S3 object listing omitted LastModified")
        if last_modified.tzinfo is None or last_modified.utcoffset() is None:
            raise RuntimeError("S3 returned a timezone-naive LastModified")
        if key in referenced_keys:
            continue
        if last_modified > cutoff:
            continue
        candidates.append({
            "key": key,
            "size": size,
            "last_modified": last_modified,
            "reason": "not_referenced_in_media_assets_or_property_media_and_older_than_grace_period",
        })
    return sorted(candidates, key=lambda candidate: candidate["key"])
