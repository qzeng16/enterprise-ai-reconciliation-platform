from io import BytesIO
from pathlib import Path
from uuid import UUID

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber

from app.core.storage_config import StorageSettings
from app.integrations.storage.factory import build_storage
from app.integrations.storage.local import LocalStorage
from app.integrations.storage.s3 import S3Storage

KEY = "a" * 32 + ".csv"
BUCKET = "test-bucket"
PREFIX = "workspace/documents"
OBJECT_KEY = f"{PREFIX}/{KEY}"


@pytest.fixture
def s3():
    # No real AWS account, calls or access keys are used by these tests.
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stub:
        yield S3Storage(BUCKET, PREFIX, client=client), stub
        stub.assert_no_pending_responses()


def test_local_factory(tmp_path):
    settings = StorageSettings(
        _env_file=None, storage_backend="local", storage_root=tmp_path
    )
    store = build_storage(settings)
    assert isinstance(store, LocalStorage)
    key = store.save(b"csv data")
    assert store.read(key, 3) == b"csv"
    store.delete(key)
    assert not Path(tmp_path, key).exists()


def test_s3_factory_no_network():
    settings = StorageSettings(
        _env_file=None,
        storage_backend="s3",
        s3_bucket=BUCKET,
        s3_prefix=PREFIX,
        s3_region="us-east-1",
    )
    store = build_storage(settings)
    assert isinstance(store, S3Storage)
    assert store._client is None


def test_s3_factory_requires_bucket():
    settings = StorageSettings(_env_file=None, storage_backend="s3", s3_bucket=None)
    with pytest.raises(ValueError, match="S3_BUCKET"):
        build_storage(settings)


@pytest.mark.parametrize(
    ("suffix", "content_type"),
    [(".csv", "text/csv"), (".pdf", "application/pdf")],
)
def test_s3_save_encrypted_non_overwriting(s3, monkeypatch, suffix, content_type):
    store, stub = s3
    monkeypatch.setattr(
        "app.integrations.storage.s3.uuid4", lambda: UUID(hex="a" * 32)
    )
    expected_key = "a" * 32 + suffix
    stub.add_response(
        "put_object",
        {"ETag": '"etag"'},
        {
            "Bucket": BUCKET,
            "Key": f"{PREFIX}/{expected_key}",
            "Body": b"content",
            "ContentType": content_type,
            "ServerSideEncryption": "AES256",
            "IfNoneMatch": "*",
        },
    )
    assert store.save(b"content", suffix) == expected_key


def test_s3_bounded_read_closes_body(s3):
    store, stub = s3
    stream = BytesIO(b"abcdef")
    stub.add_response(
        "get_object",
        {"Body": StreamingBody(stream, 6), "ContentLength": 6},
        {"Bucket": BUCKET, "Key": OBJECT_KEY},
    )
    assert store.read(KEY, 3) == b"abc"
    assert stream.closed


def test_s3_delete(s3):
    store, stub = s3
    stub.add_response("delete_object", {}, {"Bucket": BUCKET, "Key": OBJECT_KEY})
    store.delete(KEY)


def test_s3_failure_is_sanitized(s3):
    store, stub = s3
    stub.add_client_error(
        "get_object",
        service_error_code="AccessDenied",
        service_message="private server detail",
        http_status_code=403,
        expected_params={"Bucket": BUCKET, "Key": OBJECT_KEY},
    )
    with pytest.raises(OSError, match="Unable to read stored object") as exc:
        store.read(KEY, 10)
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("key", ["../secret.csv", "folder/a.csv", "a.txt", ""])
def test_s3_invalid_key_never_calls_sdk(s3, key):
    store, _ = s3
    with pytest.raises(ValueError, match="Invalid storage key"):
        store.read(key, 10)
    with pytest.raises(ValueError, match="Invalid storage key"):
        store.delete(key)


@pytest.mark.parametrize("prefix", ["", "../docs", "a//b", "/docs"])
def test_invalid_prefix(prefix):
    with pytest.raises(ValueError, match="S3_PREFIX"):
        S3Storage(BUCKET, prefix)


def test_s3_invalid_suffix(s3):
    store, _ = s3
    with pytest.raises(ValueError, match="Unsupported"):
        store.save(b"data", ".exe")
