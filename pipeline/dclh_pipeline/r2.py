"""Cloudflare R2 (S3 API) behind the raw snapshot store: write-through, read-through, bounded local cache.

`data/raw` stays the working copy every reader uses (GDAL, zipfile and plain `open` need a real path). With R2
configured (`Settings.r2_enabled`):
- a new object (or manifest) is uploaded under the same relative key, `<source>/objects/<xx>/<name>`;
- an object missing on disk is downloaded on first use (`ObjectMirror.fetch`); its mtime is touched on every
  use, so mtime is the LRU clock;
- `ObjectMirror.trim` deletes the least recently used objects above the size cap, but only objects R2 is
  confirmed to hold (same size, same sha256). A failed upload therefore never loses data.

Each remote object carries `sha256` of the stored bytes (the `.gz` file for gzipped objects) in its metadata;
the migration verifies that. The sha256 in the name is of the content before gzip (see `snapshots.py`).

Without R2 settings `get_mirror()` returns None and nothing here is called.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dclh_pipeline.settings import Settings

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
_OBJECT_NAME = re.compile(r"^[0-9a-f]{64}(\.[a-z0-9]+)+$")
# Files GDAL or the OSM cutter write next to an object; they are rebuilt on demand and never uploaded.
_DERIVED_SUFFIXES = (".gfs", ".properties", ".tmp", ".partial")
GRACE_SECONDS = 3600  # an object used within the last hour is never evicted (a job may still hold its path)


def is_object_name(name: str) -> bool:
    """A content-addressed object `<sha256><suffix>[.gz]`, not a derived file (`<sha>.power-ab12.osm.pbf`)."""
    return bool(_OBJECT_NAME.match(name)) and "-" not in name and not name.endswith(_DERIVED_SUFFIXES)


def key_for(path: Path) -> str | None:
    """`<source>/objects/<xx>/<name>` for a file inside a raw store, else None (the layout is the key)."""
    parts = path.parts
    if "objects" not in parts:
        return None
    idx = len(parts) - 1 - parts[::-1].index("objects")
    if idx < 1 or len(parts) - idx != 3:
        return None
    return "/".join(parts[idx - 1 :])


def manifest_key(source_id: str) -> str:
    return f"{source_id}/manifest.jsonl"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class RemoteInfo:
    size: int
    sha256: str | None


class RemoteStore:
    """Thin wrapper over a boto3 S3 client for one bucket."""

    def __init__(self, client: Any, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def head(self, key: str) -> RemoteInfo | None:
        try:
            meta = self.client.head_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return None
            raise
        return RemoteInfo(int(meta["ContentLength"]), (meta.get("Metadata") or {}).get("sha256"))

    def upload(self, path: Path, key: str, sha256: str | None = None) -> RemoteInfo:
        """Upload `path` unless R2 holds the same bytes; return what R2 holds afterwards (verified)."""
        sha = sha256 or sha256_of(path)
        size = path.stat().st_size
        remote = self.head(key)
        if remote is None or remote.size != size or remote.sha256 != sha:
            self.client.upload_file(str(path), self.bucket, key, ExtraArgs={"Metadata": {"sha256": sha}})
            remote = self.head(key)
        if remote is None or remote.size != size or remote.sha256 != sha:
            raise OSError(f"R2 verify failed for {key}: local {size} B {sha[:12]}, remote {remote}")
        return remote

    def download(self, key: str, dest: Path) -> None:
        """Download to a temporary name and rename, so a reader never sees a partial file."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f"{dest.name}.{os.getpid()}.tmp")
        try:
            self.client.download_file(self.bucket, key, str(tmp))
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)

    def put_bytes(self, key: str, body: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=body)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def prune(self, prefix: str, keep: int) -> list[str]:
        """Delete all but the `keep` newest keys under `prefix` (dated names: name order is age order)."""
        keys: list[str] = []
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
        for page in pages:
            keys += [obj["Key"] for obj in page.get("Contents", [])]
        old = sorted(keys, reverse=True)[keep:]
        for key in old:
            self.delete(key)
        return old


def make_client(settings: Settings) -> Any:
    import boto3
    from botocore.config import Config

    assert settings.r2_secret_access_key is not None
    return boto3.client(
        "s3",
        endpoint_url=settings.r2_endpoint,
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key.get_secret_value(),
        region_name="auto",
        config=Config(
            signature_version="s3v4",
            retries={"max_attempts": 5, "mode": "standard"},
            # R2 does not accept the default CRC32 trailer of newer boto3 versions.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            # One client is shared by the threads that check (16) or upload (up to 32) objects. With the
            # default pool of 10, urllib3 logged "Connection pool is full, discarding connection" during the
            # nightly trim (19.12.2026) and opened a new TLS connection for every request past the tenth.
            max_pool_connections=32,
        ),
    )


def remote_from_settings(settings: Settings) -> RemoteStore | None:
    if not settings.r2_enabled:
        return None
    assert settings.r2_bucket is not None
    return RemoteStore(make_client(settings), settings.r2_bucket)


class ObjectMirror:
    """R2 plus the local cache policy for one raw root."""

    def __init__(self, remote: RemoteStore, cache_bytes: int, grace_seconds: int = GRACE_SECONDS) -> None:
        self.remote = remote
        self.cache_bytes = cache_bytes
        self.grace_seconds = grace_seconds
        self._added = cache_bytes  # forces a scan on the first call of a process
        self._trim_roots: set[Path] = set()

    # --- read-through -------------------------------------------------------------------------------------

    def fetch(self, path: Path) -> bool:
        """Make `path` exist locally, downloading it if needed. True when it exists afterwards."""
        if path.exists():
            _touch(path)
            return True
        key = key_for(path)
        if key is None:
            return False
        try:
            if self.remote.head(key) is None:
                return False
            self.remote.download(key, path)
        except Exception as exc:  # network or R2 trouble: the caller then fails like on a missing file
            log.warning("R2 download of %s failed: %s", key, exc)
            return False
        self._note_added(path)
        return True

    # --- write-through ------------------------------------------------------------------------------------

    def push(self, path: Path) -> None:
        """Upload a freshly written object; a failure is logged and the file stays local (never evicted)."""
        key = key_for(path)
        if key is None or not is_object_name(path.name):
            return
        try:
            self.remote.upload(path, key)
        except Exception as exc:
            log.warning("R2 upload of %s failed, keeping it on disk: %s", key, exc)
            return
        self._note_added(path)

    def push_manifest(self, source_id: str, manifest: Path) -> None:
        try:
            self.remote.put_bytes(manifest_key(source_id), manifest.read_bytes())
        except Exception as exc:
            log.warning("R2 upload of the %s manifest failed: %s", source_id, exc)

    def delete(self, path: Path) -> None:
        """Delete an object from R2 for good (a superseded extract); the caller deletes the local file."""
        key = key_for(path)
        if key is not None:
            self.remote.delete(key)

    # --- cache bound --------------------------------------------------------------------------------------

    def _note_added(self, path: Path) -> None:
        self._added += path.stat().st_size
        root = _root_of(path)
        if root is not None:
            self._trim_roots.add(root)
        if self._added >= max(self.cache_bytes // 10, 1):
            for known in sorted(self._trim_roots):
                self.trim(known)
            self._added = 0

    def trim(self, root: Path, *, cap_bytes: int | None = None, grace_seconds: int | None = None) -> int:
        """Delete least recently used objects until the cache is within the cap; returns bytes freed.

        An object goes only when R2 holds the same size and sha256 (head), so unverified data stays.
        """
        cap = self.cache_bytes if cap_bytes is None else cap_bytes
        grace = self.grace_seconds if grace_seconds is None else grace_seconds
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in iter_objects(root)]
        total = sum(size for _, size, _ in files)
        freed = 0
        now = time.time()
        candidates = [(size, path) for mtime, size, path in sorted(files) if now - mtime >= grace]

        def _confirmed(item: tuple[int, Path]) -> bool:
            size, path = item
            key = key_for(path)
            try:
                remote = self.remote.head(key) if key else None
            except Exception as exc:
                log.warning("R2 check of %s failed, keeping it: %s", key, exc)
                return False
            return remote is not None and remote.size == size and remote.sha256 is not None

        # Heads run in parallel (110k small EGiB pages would take hours one by one), in batches, so the
        # work stops soon after the cap is reached.
        with ThreadPoolExecutor(max_workers=16) as pool:
            for start in range(0, len(candidates), 256):
                if total <= cap:
                    break
                batch = candidates[start : start + 256]
                for (size, path), ok in zip(batch, pool.map(_confirmed, batch), strict=True):
                    if total <= cap:
                        break
                    if ok:
                        path.unlink(missing_ok=True)
                        total -= size
                        freed += size
        return freed


def _touch(path: Path) -> None:
    with contextlib.suppress(OSError):  # read-only mount or a concurrent eviction: the clock is best effort
        os.utime(path)


def _root_of(path: Path) -> Path | None:
    key = key_for(path)
    return path.parents[len(key.split("/")) - 1] if key else None


def iter_objects(root: Path) -> Iterator[Path]:
    """Every content-addressed object under a raw root: `<root>/<source>/objects/<xx>/<name>`."""
    for path in root.glob("*/objects/*/*"):
        if path.is_file() and is_object_name(path.name):
            yield path


def migrate(
    mirror: ObjectMirror, root: Path, workers: int = 8, *, free: bool = True
) -> tuple[int, list[str], int]:
    """Upload every object and manifest under `root`, verifying size and sha256 in R2.

    Returns (objects verified, error lines, bytes freed). Nothing is deleted locally when any object failed;
    otherwise `trim` brings the cache down to the cap, and it too deletes only what R2 confirms.
    """

    objects = sorted(iter_objects(root))

    def _upload(path: Path) -> str | None:
        key = key_for(path)
        try:
            assert key is not None
            mirror.remote.upload(path, key)  # raises unless R2 reports the same size and sha256
        except Exception as exc:
            return f"{key or path}: {exc}"
        return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        errors = [err for err in pool.map(_upload, objects) if err]
    for manifest in sorted(root.glob("*/manifest.jsonl")):
        mirror.remote.put_bytes(manifest_key(manifest.parent.name), manifest.read_bytes())
    if errors:
        return len(objects) - len(errors), errors, 0
    return len(objects), [], mirror.trim(root) if free else 0


_UNSET: Any = object()
_mirror: Any = _UNSET


def get_mirror() -> ObjectMirror | None:
    """The process-wide mirror built from settings, or None when R2 is not configured."""
    global _mirror
    if _mirror is _UNSET:
        from dclh_pipeline.settings import get_settings

        settings = get_settings()
        remote = remote_from_settings(settings)
        _mirror = ObjectMirror(remote, int(settings.r2_cache_gb * 1024**3)) if remote else None
    return _mirror  # type: ignore[no-any-return]


def set_mirror(mirror: ObjectMirror | None) -> None:
    """Replace the mirror (tests); `reset_mirror` goes back to reading the settings."""
    global _mirror
    _mirror = mirror


def reset_mirror() -> None:
    global _mirror
    _mirror = _UNSET
