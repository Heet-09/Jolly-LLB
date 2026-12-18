"""Where uploaded files live. APP_ENV=local -> disk, dev/prod -> S3.
Callers deal in opaque keys; they never touch paths or buckets."""
import shutil
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Protocol

from app.config import get_settings


class FileStore(Protocol):
    def save(self, key: str, src_path: Path) -> str:
        """Store the file at src_path; returns the key to persist on the document row."""

    def local_copy(self, key: str):
        """Context manager yielding a local Path to read the file from."""

    def delete(self, key: str) -> None: ...


class LocalFileStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / key  # absolute keys (rows from before this change) pass through

    def save(self, key: str, src_path: Path) -> str:
        shutil.copyfile(src_path, self._path(key))
        return key

    @contextmanager
    def local_copy(self, key: str) -> Iterator[Path]:
        yield self._path(key)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3FileStore:
    def __init__(self, bucket: str, prefix: str, region: str | None):
        import boto3  # credentials come from the IAM role / standard AWS env chain

        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.client = boto3.client("s3", region_name=region)

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def save(self, key: str, src_path: Path) -> str:
        self.client.upload_file(str(src_path), self.bucket, self._key(key))
        return key

    @contextmanager
    def local_copy(self, key: str) -> Iterator[Path]:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / Path(key).name
            self.client.download_file(self.bucket, self._key(key), str(dest))
            yield dest

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))


@lru_cache
def get_file_store() -> FileStore:
    s = get_settings()
    if s.storage_backend == "s3":
        return S3FileStore(s.s3_bucket, s.s3_prefix, s.s3_region)
    return LocalFileStore(s.upload_dir)
