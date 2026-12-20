"""Private S3 storage using the SDK's standard credential provider chain."""

import re
from threading import Lock
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

_KEY = re.compile(r"[0-9a-f]{32}\.(?:csv|pdf)")
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


class S3Storage:
    def __init__(
        self, bucket: str, prefix: str, region: str | None = None, client=None
    ):
        if not bucket.strip():
            raise ValueError("S3_BUCKET is required")
        segments = prefix.split("/")
        if not segments or any(not _SEGMENT.fullmatch(part) for part in segments):
            raise ValueError("S3_PREFIX must contain valid nonempty path segments")
        self.bucket = bucket
        self.prefix = prefix
        self.region = region
        self._client = client
        self._lock = Lock()

    def _get_client(self):
        # No AWS call or credential lookup during module import or local startup.
        # The client is first used inside the API process or the claimed worker.
        with self._lock:
            if self._client is None:
                import boto3
                from botocore.config import Config

                self._client = boto3.session.Session().client(
                    "s3",
                    region_name=self.region,
                    config=Config(
                        connect_timeout=5,
                        read_timeout=30,
                        retries={"mode": "standard", "total_max_attempts": 3},
                    ),
                )
            return self._client

    def _object_key(self, key: str) -> str:
        if not _KEY.fullmatch(key):
            raise ValueError("Invalid storage key")
        return f"{self.prefix}/{key}"

    def save(self, content: bytes, suffix: str = ".csv") -> str:
        if suffix not in {".csv", ".pdf"}:
            raise ValueError("Unsupported stored file suffix")
        key = f"{uuid4().hex}{suffix}"
        try:
            self._get_client().put_object(
                Bucket=self.bucket,
                Key=self._object_key(key),
                Body=content,
                ContentType="application/pdf" if suffix == ".pdf" else "text/csv",
                ServerSideEncryption="AES256",
                IfNoneMatch="*",
            )
        except (BotoCoreError, ClientError) as exc:
            raise OSError("Unable to write stored object") from exc
        return key

    def read(self, key: str, max_bytes: int) -> bytes:
        object_key = self._object_key(key)
        if max_bytes < 0:
            raise ValueError("Invalid read limit")
        try:
            response = self._get_client().get_object(
                Bucket=self.bucket,
                Key=object_key,
            )
            # Reconciliation and document services verify the original checksum.
            # Read no more than the caller's limit and release the connection.
            body = response["Body"]
            try:
                return body.read(max_bytes)
            finally:
                body.close()
        except (BotoCoreError, ClientError) as exc:
            raise OSError("Unable to read stored object") from exc

    def delete(self, key: str) -> None:
        object_key = self._object_key(key)
        try:
            self._get_client().delete_object(Bucket=self.bucket, Key=object_key)
        except (BotoCoreError, ClientError) as exc:
            raise OSError("Unable to delete stored object") from exc
