"""Small injectable S3-compatible helpers for Cloud.ru contract validation.

No client is created at import time and no credentials are read here. Callers must
supply an explicitly configured boto3 client, which keeps this module testable
without a bucket or live Cloud.ru access.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_object_args(bucket: str, key: str, content_type: str, sha256: str) -> None:
    if not bucket or not key or key.startswith("/") or ".." in key.split("/"):
        raise ValueError("bucket and a safe relative object key are required")
    if not content_type or "/" not in content_type:
        raise ValueError("a valid content type is required")
    if not _SHA256_RE.fullmatch(sha256 or ""):
        raise ValueError("sha256 must be a lowercase hexadecimal SHA-256 digest")


def presign_put(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    content_type: str,
    sha256: str,
    expires_in: int = 600,
) -> str:
    """Create a short-lived PUT URL with content type and SHA-256 metadata signed."""
    _validate_object_args(bucket, key, content_type, sha256)
    if not 1 <= expires_in <= 3600:
        raise ValueError("presigned URL expiry must be between 1 and 3600 seconds")
    return s3_client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": bucket,
            "Key": key,
            "ContentType": content_type,
            "Metadata": {"sha256": sha256},
        },
        ExpiresIn=expires_in,
        HttpMethod="PUT",
    )


def presign_get(s3_client: Any, *, bucket: str, key: str, expires_in: int = 600) -> str:
    if not bucket or not key or key.startswith("/") or ".." in key.split("/"):
        raise ValueError("bucket and a safe relative object key are required")
    if not 1 <= expires_in <= 3600:
        raise ValueError("presigned URL expiry must be between 1 and 3600 seconds")
    return s3_client.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": key},
        ExpiresIn=expires_in,
        HttpMethod="GET",
    )


def verify_head_object(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    expected_size: int,
    expected_sha256: str,
) -> bool:
    """Verify size and user metadata; ETag is intentionally not treated as SHA-256."""
    if expected_size < 0 or not _SHA256_RE.fullmatch(expected_sha256 or ""):
        raise ValueError("expected size and SHA-256 are invalid")
    response = s3_client.head_object(Bucket=bucket, Key=key)
    metadata = {str(k).lower(): str(v).lower() for k, v in (response.get("Metadata") or {}).items()}
    return (
        response.get("ContentLength") == expected_size
        and metadata.get("sha256") == expected_sha256
    )


def signed_headers_from_url(url: str) -> set[str]:
    """Expose the SigV4 signed-header list for deterministic SDK contract tests."""
    query = parse_qs(urlparse(url).query)
    return set(query.get("X-Amz-SignedHeaders", [""])[0].lower().split(";"))
