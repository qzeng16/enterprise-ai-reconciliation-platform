from app.core.storage_config import StorageSettings, storage_settings
from app.integrations.storage.base import ObjectStorage
from app.integrations.storage.local import LocalStorage


def build_storage(settings: StorageSettings) -> ObjectStorage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.storage_root)
    if not settings.s3_bucket:
        raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
    # Boto3 is not needed by developers running the default local backend.
    from app.integrations.storage.s3 import S3Storage

    return S3Storage(settings.s3_bucket, settings.s3_prefix, settings.s3_region)


storage = build_storage(storage_settings)
