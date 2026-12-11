"""Small injectable S3-compatible helpers for Cloud.ru contract validation.

No client is created at import time and no credentials are read here. Callers must
supply an explicitly configured boto3 client, which keeps this module testable
without a bucket or live Cloud.ru access.
"""
from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import parse_qs, urlparse


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha256_header_value(sha256: str) -> str:
    if not _SHA256_RE.fullmatch(sha256 or ""):
        raise ValueError("sha256 must be a lowercase hexadecimal SHA-256 digest")
    return base64.b64encode(bytes.fromhex(sha256)).decode("ascii")


def _validate_key(bucket: str, key: str) -> None:
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket or "")
        or not key or key.startswith("/")
        or any(part in {"", ".", ".."} for part in key.split("/"))
        or "\\" in key or any(ord(char) < 32 for char in key)
    ):
        raise ValueError("bucket and a safe relative object key are required")


def _validate_object_args(bucket: str, key: str, content_type: str, sha256: str) -> None:
    _validate_key(bucket, key)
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
            "ChecksumSHA256": _sha256_header_value(sha256),
            "Metadata": {"sha256": sha256},
        },
        ExpiresIn=expires_in,
        HttpMethod="PUT",
    )


def presign_get(s3_client: Any, *, bucket: str, key: str, expires_in: int = 600) -> str:
    _validate_key(bucket, key)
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



def head_object_matches_or_missing(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    expected_size: int,
    expected_sha256: str,
) -> bool:
    """Return true only for a matching object; missing/mismatched objects return false.

    Authentication, missing-bucket, and network failures propagate to the caller.
    """
    try:
        return verify_head_object(
            s3_client, bucket=bucket, key=key,
            expected_size=expected_size, expected_sha256=expected_sha256,
        )
    except Exception as exc:
        if _head_is_missing_object(exc):
            return False
        raise



def signed_headers_from_url(url: str) -> set[str]:
    """Expose the SigV4 signed-header list for deterministic SDK contract tests."""
    query = parse_qs(urlparse(url).query)
    return set(query.get("X-Amz-SignedHeaders", [""])[0].lower().split(";"))


def create_cloudru_s3_client(environ=None):
    """Build a private Cloud.ru S3 client from explicit environment configuration."""
    import os
    from botocore.config import Config

    values = os.environ if environ is None else environ
    endpoint = str(values.get("CLOUDRU_S3_ENDPOINT", "https://s3.cloud.ru")).strip().rstrip("/")
    region = str(values.get("CLOUDRU_S3_REGION", "ru-central-1")).strip()
    access_key = str(values.get("CLOUDRU_S3_ACCESS_KEY_ID", "")).strip()
    secret_key = str(values.get("CLOUDRU_S3_SECRET_ACCESS_KEY", "")).strip()
    if not endpoint.startswith("https://") or not region or not access_key or not secret_key:
        raise RuntimeError("Cloud.ru S3 configuration is incomplete or insecure")
    parsed = urlparse(endpoint)
    if (
        parsed.hostname != "s3.cloud.ru" or parsed.port not in (None, 443)
        or parsed.username or parsed.password
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment
    ):
        raise RuntimeError("Cloud.ru S3 endpoint is not an approved endpoint")
    import boto3
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=60,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def cloudru_bucket_name(environ=None) -> str:
    import os
    values = os.environ if environ is None else environ
    bucket = str(values.get("CLOUDRU_S3_BUCKET", "")).strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise RuntimeError("CLOUDRU_S3_BUCKET is not configured or invalid")
    return bucket


def _head_is_missing_object(exc: Exception) -> bool:
    """Return true only for a missing key, never for a missing bucket or bad auth."""
    try:
        from botocore.exceptions import ClientError
    except ImportError:
        return False
    if not isinstance(exc, ClientError):
        return False
    response = exc.response or {}
    code = str((response.get("Error") or {}).get("Code") or "")
    return code in {"NoSuchKey", "NotFound", "404"}


def upload_verified_bytes(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    body: bytes,
    content_type: str,
    expected_sha256: str | None = None,
    reuse_existing: bool = False,
) -> dict:
    """Upload and verify bytes; on retries, reuse a matching object from an earlier PUT."""
    import hashlib

    if not isinstance(body, (bytes, bytearray, memoryview)) or not body:
        raise ValueError("body must contain non-empty bytes")
    raw = bytes(body)
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and expected_sha256 != digest:
        raise ValueError("body checksum does not match expected_sha256")
    _validate_object_args(bucket, key, content_type, digest)

    # A worker may crash after Cloud.ru accepted PUT but before PostgreSQL READY.
    # On retry only, avoid spending another PUT if the deterministic object already
    # has the expected size and digest metadata. A missing key falls through to PUT;
    # auth, missing-bucket, and other errors are propagated, not mistaken for absence.
    if reuse_existing:
        try:
            if verify_head_object(
                s3_client, bucket=bucket, key=key,
                expected_size=len(raw), expected_sha256=digest,
            ):
                return {
                    "storage_provider": "cloudru",
                    "storage_key": key,
                    "size_bytes": len(raw),
                    "checksum_sha256": digest,
                    "verified": True,
                    "reused_existing": True,
                }
        except Exception as exc:
            if not _head_is_missing_object(exc):
                raise

    # Cloud.ru validates payload bytes against this checksum during PUT.
    s3_client.put_object(
        Bucket=bucket,
        Key=key,
        Body=raw,
        ContentType=content_type,
        ChecksumSHA256=_sha256_header_value(digest),
        Metadata={"sha256": digest},
    )
    if not verify_head_object(
        s3_client, bucket=bucket, key=key,
        expected_size=len(raw), expected_sha256=digest,
    ):
        raise RuntimeError("Cloud.ru object verification failed")
    return {
        "storage_provider": "cloudru",
        "storage_key": key,
        "size_bytes": len(raw),
        "checksum_sha256": digest,
        "verified": True,
        "reused_existing": False,
    }


def download_object_bytes(
    s3_client: Any,
    *,
    bucket: str,
    key: str,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    max_bytes: int = 50 * 1024 * 1024,
) -> bytes:
    """Restore a private object with bounded streaming and optional integrity checks.

    The default cap protects callers from accidentally loading an unbounded object
    into memory. Restore callers should pass the size and SHA-256 from media_assets;
    the function never trusts ETag as a content checksum.
    """
    import hashlib

    _validate_key(bucket, key)
    safe_limit = int(max_bytes)
    if safe_limit < 1:
        raise ValueError("max_bytes must be positive")
    if expected_size is not None and expected_size <= 0:
        raise ValueError("expected_size must be positive")
    if expected_sha256 is not None and not _SHA256_RE.fullmatch(expected_sha256):
        raise ValueError("expected_sha256 must be a lowercase SHA-256 digest")

    response = s3_client.get_object(Bucket=bucket, Key=key)
    body = response.get("Body")
    if body is None:
        raise RuntimeError("Cloud.ru returned an empty object body")

    try:
        declared_size = response.get("ContentLength")
        if declared_size is not None:
            declared_size = int(declared_size)
            if declared_size > safe_limit:
                raise ValueError("Cloud.ru object exceeds the configured restore size limit")
            if expected_size is not None and declared_size != expected_size:
                raise ValueError("Cloud.ru object size does not match the media asset")
        chunks = bytearray()
        digest = hashlib.sha256()
        total = 0
        while True:
            chunk = body.read(min(64 * 1024, safe_limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > safe_limit:
                raise ValueError("Cloud.ru object exceeds the configured restore size limit")
            chunks.extend(chunk)
            digest.update(chunk)

        if declared_size is not None and total != declared_size:
            raise ValueError("Cloud.ru object download was incomplete")
        if expected_size is not None and total != expected_size:
            raise ValueError("Restored object size does not match the media asset")
        if expected_sha256 is not None and digest.hexdigest() != expected_sha256:
            raise ValueError("Restored object SHA-256 does not match the media asset")
        return bytes(chunks)
    finally:
        close = getattr(body, "close", None)
        if callable(close):
            close()
