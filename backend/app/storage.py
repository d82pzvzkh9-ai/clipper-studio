"""Object storage abstraction: local filesystem in development, S3-compatible in production.

Keys look like `campaigns/<campaign_id>/sources/<id>.mp4`. Nothing is publicly
readable; media is served through authenticated API endpoints or short-lived
signed URLs.
"""

import hashlib
import hmac
import shutil
import time
from pathlib import Path
from typing import Protocol

from app.config import get_settings


class Storage(Protocol):
    def put_file(self, key: str, path: Path) -> None: ...
    def get_to_path(self, key: str, dest: Path) -> Path: ...
    def local_path(self, key: str) -> Path | None: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> int: ...
    def exists(self, key: str) -> bool: ...
    def presigned_url(self, key: str, expires: int = 3600) -> str: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root)):
            raise ValueError("invalid storage key")
        return p

    def put_file(self, key: str, path: Path) -> None:
        dest = self._p(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if Path(path).resolve() != dest:
            shutil.copyfile(path, dest)

    def get_to_path(self, key: str, dest: Path) -> Path:
        src = self._p(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return dest

    def local_path(self, key: str) -> Path | None:
        p = self._p(key)
        return p if p.exists() else None

    def delete(self, key: str) -> None:
        self._p(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> int:
        p = self._p(prefix)
        if not p.exists():
            return 0
        n = sum(1 for f in p.rglob("*") if f.is_file()) if p.is_dir() else 1
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        return n

    def exists(self, key: str) -> bool:
        return self._p(key).exists()

    def presigned_url(self, key: str, expires: int = 3600) -> str:
        s = get_settings()
        base = s.public_media_base_url or f"{s.api_base_url}/api/media/signed"
        exp = int(time.time()) + expires
        sig = sign_media(key, exp)
        return f"{base}?key={key}&exp={exp}&sig={sig}"


class S3Storage:
    def __init__(self, bucket: str, endpoint_url: str | None, region: str | None):
        import boto3

        self.bucket = bucket
        self.s3 = boto3.client("s3", endpoint_url=endpoint_url, region_name=region)

    def put_file(self, key: str, path: Path) -> None:
        self.s3.upload_file(str(path), self.bucket, key)

    def get_to_path(self, key: str, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.s3.download_file(self.bucket, key, str(dest))
        return dest

    def local_path(self, key: str) -> Path | None:
        return None

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix: str) -> int:
        n = 0
        paginator = self.s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objs:
                self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": objs})
                n += len(objs)
        return n

    def exists(self, key: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def presigned_url(self, key: str, expires: int = 3600) -> str:
        return self.s3.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires)


def sign_media(key: str, exp: int) -> str:
    secret = (get_settings().admin_token or get_settings().encryption_key or "dev-secret").encode()
    return hmac.new(secret, f"{key}:{exp}".encode(), hashlib.sha256).hexdigest()


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        if s.storage_backend == "s3":
            if not s.s3_bucket:
                raise RuntimeError("STORAGE_BACKEND=s3 requires S3_BUCKET")
            _storage = S3Storage(s.s3_bucket, s.s3_endpoint_url, s.s3_region)
        else:
            _storage = LocalStorage(s.storage_root)
    return _storage


def reset_storage() -> None:
    global _storage
    _storage = None


def materialize(key: str, work_dir: Path) -> Path:
    """Return a local path for `key`, downloading from remote storage if needed."""
    st = get_storage()
    p = st.local_path(key)
    if p is not None:
        return p
    return st.get_to_path(key, work_dir / Path(key).name)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
