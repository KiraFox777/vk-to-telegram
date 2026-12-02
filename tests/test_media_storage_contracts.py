import hashlib
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from botocore.stub import Stubber

from media_storage import presign_get, presign_put, signed_headers_from_url, verify_head_object


ENDPOINT = "https://s3.cloud.ru"
BUCKET = "contract-test-private"
KEY = "media/opaque-asset-id/original.jpg"
BODY = b"contract test image bytes"
SHA256 = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def s3():
    return boto3.client(
        "s3",
        endpoint_url=ENDPOINT,
        region_name="ru-central-1",
        aws_access_key_id="test-tenant:test-key",
        aws_secret_access_key="test-secret-not-a-real-credential",
    )


def test_presigned_put_is_local_signed_and_binds_content_type_and_checksum_metadata(s3):
    url = presign_put(
        s3,
        bucket=BUCKET,
        key=KEY,
        content_type="image/jpeg",
        sha256=SHA256,
        expires_in=300,
    )
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "s3.cloud.ru"
    assert parsed.path.endswith(f"/{BUCKET}/{KEY}")
    assert query["X-Amz-Expires"] == ["300"]
    assert "X-Amz-Signature" in query
    assert {"content-type", "host", "x-amz-meta-sha256"} <= signed_headers_from_url(url)


def test_presigned_get_is_private_scoped_and_short_lived(s3):
    url = presign_get(s3, bucket=BUCKET, key=KEY, expires_in=120)
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "s3.cloud.ru"
    assert parsed.path.endswith(f"/{BUCKET}/{KEY}")
    assert query["X-Amz-Expires"] == ["120"]
    assert "X-Amz-Signature" in query
    assert "x-amz-acl" not in url.lower()


@pytest.mark.parametrize(
    ("bucket", "key", "content_type", "sha256"),
    [
        ("", KEY, "image/jpeg", SHA256),
        (BUCKET, "../escape.jpg", "image/jpeg", SHA256),
        (BUCKET, KEY, "invalid", SHA256),
        (BUCKET, KEY, "image/jpeg", "not-a-digest"),
    ],
)
def test_presign_put_rejects_invalid_scope_or_metadata(s3, bucket, key, content_type, sha256):
    with pytest.raises(ValueError):
        presign_put(
            s3, bucket=bucket, key=key, content_type=content_type, sha256=sha256
        )


def test_presign_put_rejects_long_expiry(s3):
    with pytest.raises(ValueError):
        presign_put(
            s3, bucket=BUCKET, key=KEY, content_type="image/jpeg",
            sha256=SHA256, expires_in=7200,
        )


def test_head_verification_checks_size_and_sha256_metadata_without_trusting_etag(s3):
    stubber = Stubber(s3)
    stubber.add_response(
        "head_object",
        {
            "ContentLength": len(BODY),
            "ETag": '"not-the-sha256"',
            "Metadata": {"sha256": SHA256},
        },
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        assert verify_head_object(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        )


def test_head_verification_rejects_wrong_checksum_or_size(s3):
    stubber = Stubber(s3)
    stubber.add_response(
        "head_object",
        {"ContentLength": len(BODY) + 1, "Metadata": {"sha256": "0" * 64}},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        assert not verify_head_object(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        )
