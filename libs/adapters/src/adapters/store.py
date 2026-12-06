"""Object storage for the worker: a local directory for tests, Cloud Storage in Cloud Run.

The worker only downloads and uploads by key, so the interface is two methods.
A missing key raises SegmentMissing in both implementations.
"""

import shutil
from pathlib import Path
from typing import Protocol


class SegmentMissing(LookupError):
    """The requested key does not exist in the store."""


class ObjectStore(Protocol):
    def download(self, key: str, dst: Path) -> None: ...

    def upload(self, src: Path, key: str) -> None: ...


class LocalStore:
    """Keys are paths under root. Used by the evals."""

    def __init__(self, root: Path):
        self.root = root

    def download(self, key: str, dst: Path) -> None:
        source = self.root / key
        if not source.exists():
            raise SegmentMissing(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dst)

    def upload(self, src: Path, key: str) -> None:
        target = self.root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)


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
            raise SegmentMissing(key) from exc

    def upload(self, src: Path, key: str) -> None:
        self._bucket.blob(key).upload_from_filename(str(src))
