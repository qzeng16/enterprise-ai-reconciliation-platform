from pathlib import Path
from uuid import uuid4

from app.core.config import PROJECT_ROOT


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def save(self, content: bytes, suffix: str = ".csv") -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        if suffix not in {".csv", ".pdf"}:
            raise ValueError("Unsupported stored file suffix")
        key = f"{uuid4().hex}{suffix}"
        path = self.root / key
        handle = path.open("xb")
        try:
            with handle:
                handle.write(content)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return key

    def _resolve(self, key: str) -> Path:
        if not key or Path(key).name != key:
            raise ValueError("Invalid storage key")
        path = self.root / key
        if path.is_symlink() or path.resolve().parent != self.root.resolve():
            raise ValueError("Invalid storage path")
        return path

    def read(self, key: str, max_bytes: int) -> bytes:
        with self._resolve(key).open("rb") as handle:
            return handle.read(max_bytes)

    def delete(self, key: str) -> None:
        self._resolve(key).unlink(missing_ok=True)


storage = LocalStorage(PROJECT_ROOT / "storage" / "documents")
