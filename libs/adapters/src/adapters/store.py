"""Object storage by key: a local directory for tests, a Cloud Storage bucket in Cloud Run.

Both implementations raise ObjectMissing for a key that does not exist.
"""

import shutil
from pathlib import Path
from typing import Protocol


class ObjectMissing(LookupError):
    """The requested key does not exist in the store."""


class ObjectStore(Protocol):
    def download(self, key: str, dst: Path) -> None: ...

    def upload(self, src: Path, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...

    def list(self, prefix: str) -> list[str]:
        """Return every key that starts with prefix, sorted."""
        ...

    def read_text(self, key: str) -> str: ...

    def write_text(self, key: str, text: str) -> None: ...


class LocalStore:
    """Keys are paths under root. Used by the evals."""

    def __init__(self, root: Path):
        self.root = root

    def download(self, key: str, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._existing(key), dst)

    def upload(self, src: Path, key: str) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str) -> list[str]:
        if not self.root.exists():
            return []
        keys = (p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        return sorted(k for k in keys if k.startswith(prefix))

    def read_text(self, key: str) -> str:
        return self._existing(key).read_text()

    def write_text(self, key: str, text: str) -> None:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def _path(self, key: str) -> Path:
        return self.root / key

    def _existing(self, key: str) -> Path:
        path = self._path(key)
        if not path.is_file():
            raise ObjectMissing(key)
        return path


class GcsStore:
    """Keys are object names in one bucket. Auth comes from the Cloud Run service account."""

    def __init__(self, bucket_name: str):
        from google.cloud import storage

        self._bucket = storage.Client().bucket(bucket_name)

    def download(self, key: str, dst: Path) -> None:
        from google.api_core.exceptions import NotFound

        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._bucket.blob(key).download_to_filename(str(dst))
        except NotFound as exc:
            dst.unlink(missing_ok=True)  # the client leaves an empty file behind
            raise ObjectMissing(key) from exc

    def upload(self, src: Path, key: str) -> None:
        self._bucket.blob(key).upload_from_filename(str(src))

    def exists(self, key: str) -> bool:
        return self._bucket.blob(key).exists()

    def list(self, prefix: str) -> list[str]:
        return sorted(blob.name for blob in self._bucket.list_blobs(prefix=prefix))

    def read_text(self, key: str) -> str:
        from google.api_core.exceptions import NotFound

        try:
            return self._bucket.blob(key).download_as_text()
        except NotFound as exc:
            raise ObjectMissing(key) from exc

    def write_text(self, key: str, text: str) -> None:
        self._bucket.blob(key).upload_from_string(text)
