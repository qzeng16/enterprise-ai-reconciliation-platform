"""Storage contract consumed by the API, reconciliation engine and workers."""

from typing import Protocol


class ObjectStorage(Protocol):
    def save(self, content: bytes, suffix: str = ".csv") -> str: ...

    def read(self, key: str, max_bytes: int) -> bytes: ...

    def delete(self, key: str) -> None: ...
