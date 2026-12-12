import base64
import hashlib
import io
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from botocore.response import StreamingBody

from media_storage import (
    head_object_matches_or_missing, presign_get, presign_put,
    signed_headers_from_url, verify_head_object,
)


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
    assert {"content-type", "host", "x-amz-meta-sha256", "x-amz-checksum-sha256"} <= signed_headers_from_url(url)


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
        (BUCKET, "media\\escape.jpg", "image/jpeg", SHA256),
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


def test_head_object_matches_or_missing_only_swallows_missing_key(s3):
    with Stubber(s3) as stubber:
        stubber.add_client_error(
            "head_object", service_error_code="NoSuchKey",
            service_message="Not Found", http_status_code=404,
            expected_params={"Bucket": BUCKET, "Key": KEY},
        )
        assert head_object_matches_or_missing(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        ) is False

    with Stubber(s3) as stubber:
        stubber.add_response(
            "head_object",
            {"ContentLength": len(BODY), "Metadata": {"sha256": SHA256}},
            {"Bucket": BUCKET, "Key": KEY},
        )
        assert head_object_matches_or_missing(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        ) is True

    with Stubber(s3) as stubber:
        stubber.add_client_error(
            "head_object", service_error_code="NoSuchBucket",
            service_message="Bucket missing", http_status_code=404,
            expected_params={"Bucket": BUCKET, "Key": KEY},
        )
        with pytest.raises(ClientError):
            head_object_matches_or_missing(
                s3, bucket=BUCKET, key=KEY,
                expected_size=len(BODY), expected_sha256=SHA256,
            )




def test_head_object_matches_or_missing_returns_false_for_mismatched_metadata(s3):
    with Stubber(s3) as stubber:
        stubber.add_response(
            "head_object",
            {"ContentLength": len(BODY) + 1, "Metadata": {"sha256": SHA256}},
            {"Bucket": BUCKET, "Key": KEY},
        )
        assert head_object_matches_or_missing(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        ) is False

def test_create_cloudru_client_requires_https_and_complete_credentials():
    from media_storage import create_cloudru_s3_client

    with pytest.raises(RuntimeError):
        create_cloudru_s3_client({
            "CLOUDRU_S3_ENDPOINT": "http://s3.cloud.ru",
            "CLOUDRU_S3_REGION": "ru-central-1",
            "CLOUDRU_S3_ACCESS_KEY_ID": "tenant:key",
            "CLOUDRU_S3_SECRET_ACCESS_KEY": "secret",
        })
    with pytest.raises(RuntimeError):
        create_cloudru_s3_client({
            "CLOUDRU_S3_ENDPOINT": "https://s3.cloud.ru",
            "CLOUDRU_S3_REGION": "ru-central-1",
        })


def test_create_cloudru_client_rejects_unapproved_endpoint_and_embedded_credentials():
    from media_storage import create_cloudru_s3_client

    base = {
        "CLOUDRU_S3_REGION": "ru-central-1",
        "CLOUDRU_S3_ACCESS_KEY_ID": "tenant:key",
        "CLOUDRU_S3_SECRET_ACCESS_KEY": "secret",
    }
    with pytest.raises(RuntimeError, match="approved endpoint"):
        create_cloudru_s3_client({
            **base, "CLOUDRU_S3_ENDPOINT": "https://attacker.example",
        })
    with pytest.raises(RuntimeError, match="approved endpoint"):
        create_cloudru_s3_client({
            **base, "CLOUDRU_S3_ENDPOINT": "https://embedded:credential@s3.cloud.ru",
        })


def test_upload_verified_bytes_puts_sha_metadata_then_verifies_head(s3):
    from media_storage import upload_verified_bytes

    stubber = Stubber(s3)
    stubber.add_response(
        "put_object",
        {"ETag": '"etag-is-not-a-checksum"'},
        {
            "Bucket": BUCKET, "Key": KEY, "Body": BODY,
            "ContentType": "image/jpeg",
            "ChecksumSHA256": base64.b64encode(bytes.fromhex(SHA256)).decode("ascii"),
            "Metadata": {"sha256": SHA256},
        },
    )
    stubber.add_response(
        "head_object",
        {"ContentLength": len(BODY), "Metadata": {"sha256": SHA256}},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        result = upload_verified_bytes(
            s3, bucket=BUCKET, key=KEY, body=BODY,
            content_type="image/jpeg", expected_sha256=SHA256,
        )
    assert result == {
        "storage_provider": "cloudru",
        "storage_key": KEY,
        "size_bytes": len(BODY),
        "checksum_sha256": SHA256,
        "verified": True,
        "reused_existing": False,
    }


def test_upload_verified_bytes_reuses_matching_object_on_retry_without_put(s3):
    from media_storage import upload_verified_bytes

    stubber = Stubber(s3)
    stubber.add_response(
        "head_object",
        {"ContentLength": len(BODY), "Metadata": {"sha256": SHA256}},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        result = upload_verified_bytes(
            s3, bucket=BUCKET, key=KEY, body=BODY,
            content_type="image/jpeg", expected_sha256=SHA256,
            reuse_existing=True,
        )
    assert result["verified"] is True
    assert result["reused_existing"] is True


def test_upload_verified_bytes_missing_key_on_retry_falls_through_to_put(s3):
    from media_storage import upload_verified_bytes

    stubber = Stubber(s3)
    stubber.add_client_error(
        "head_object", service_error_code="NoSuchKey",
        service_message="The specified key does not exist",
        http_status_code=404, expected_params={"Bucket": BUCKET, "Key": KEY},
    )
    stubber.add_response(
        "put_object", {"ETag": '"etag"'},
        {
            "Bucket": BUCKET, "Key": KEY, "Body": BODY,
            "ContentType": "image/jpeg",
            "ChecksumSHA256": base64.b64encode(bytes.fromhex(SHA256)).decode("ascii"),
            "Metadata": {"sha256": SHA256},
        },
    )
    stubber.add_response(
        "head_object",
        {"ContentLength": len(BODY), "Metadata": {"sha256": SHA256}},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        result = upload_verified_bytes(
            s3, bucket=BUCKET, key=KEY, body=BODY,
            content_type="image/jpeg", expected_sha256=SHA256,
            reuse_existing=True,
        )
    assert result["verified"] is True
    assert result["reused_existing"] is False


def test_upload_verified_bytes_does_not_hide_missing_bucket_or_auth_errors(s3):
    from media_storage import upload_verified_bytes

    stubber = Stubber(s3)
    stubber.add_client_error(
        "head_object", service_error_code="NoSuchBucket",
        service_message="The bucket does not exist",
        http_status_code=404, expected_params={"Bucket": BUCKET, "Key": KEY},
    )
    with stubber, pytest.raises(ClientError):
        upload_verified_bytes(
            s3, bucket=BUCKET, key=KEY, body=BODY,
            content_type="image/jpeg", expected_sha256=SHA256,
            reuse_existing=True,
        )


def test_upload_verified_bytes_rejects_checksum_mismatch_before_network(s3):
    from media_storage import upload_verified_bytes

    with pytest.raises(ValueError, match="checksum"):
        upload_verified_bytes(
            s3, bucket=BUCKET, key=KEY, body=BODY,
            content_type="image/jpeg", expected_sha256="0" * 64,
        )



def test_download_object_bytes_streams_and_verifies_expected_size_and_sha256(s3):
    from media_storage import download_object_bytes

    body = StreamingBody(io.BytesIO(BODY), len(BODY))
    stubber = Stubber(s3)
    stubber.add_response(
        "get_object",
        {"Body": body, "ContentLength": len(BODY)},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        restored = download_object_bytes(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256=SHA256,
        )
    assert restored == BODY
    assert body._raw_stream.closed


def test_download_object_bytes_rejects_size_limit_before_reading(s3):
    from media_storage import download_object_bytes

    body = StreamingBody(io.BytesIO(BODY), len(BODY))
    stubber = Stubber(s3)
    stubber.add_response(
        "get_object",
        {"Body": body, "ContentLength": len(BODY)},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber, pytest.raises(ValueError, match="size limit"):
        download_object_bytes(s3, bucket=BUCKET, key=KEY, max_bytes=len(BODY) - 1)
    assert body._raw_stream.closed


def test_download_object_bytes_rejects_wrong_checksum(s3):
    from media_storage import download_object_bytes

    body = StreamingBody(io.BytesIO(BODY), len(BODY))
    stubber = Stubber(s3)
    stubber.add_response(
        "get_object",
        {"Body": body, "ContentLength": len(BODY)},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber, pytest.raises(ValueError, match="SHA-256"):
        download_object_bytes(
            s3, bucket=BUCKET, key=KEY,
            expected_size=len(BODY), expected_sha256="0" * 64,
        )
    assert body._raw_stream.closed



def test_download_object_bytes_rejects_truncated_stream(s3):
    from media_storage import download_object_bytes

    truncated = BODY[:-3]
    body = StreamingBody(io.BytesIO(truncated), len(truncated))
    stubber = Stubber(s3)
    stubber.add_response(
        "get_object",
        {"Body": body, "ContentLength": len(BODY)},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber, pytest.raises(ValueError, match="incomplete"):
        download_object_bytes(s3, bucket=BUCKET, key=KEY)
    assert body._raw_stream.closed
