"""Content-addressed store for raw source snapshots.

Layout under `data/raw/<source_id>/`:
- `objects/<sha256[:2]>/<sha256><suffix>`: raw bytes, stored once per distinct content.
- `manifest.jsonl`: one line per fetch (date, hash, URL, whether parse succeeded).

Manifest paths are relative to the store root (`<source_id>/objects/...`), so the host and the containers
can mount the data folder at different places and still read the same manifest. Older manifests with absolute
paths are rebased onto the root when read, and rewritten as relative on the next `mark_good`.

A fetch that returns identical bytes adds a manifest line (so `as_of` moves forward) but no new object.

An object can be stored gzipped as `<sha256><suffix>.gz`. The name keeps the hash of the uncompressed bytes,
so identical content is still stored once and a bundle that names `<sha256><suffix>` finds either form
(`stored_object`).

With Cloudflare R2 configured (`r2.py`), every object and manifest written here is also uploaded under the
same relative key, and `data/raw` becomes a size-bounded cache: an evicted object is downloaded again when
`latest()`, `latest_good()` or `stored_object()` hands out its path. Without R2 nothing changes.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import shutil
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dclh_pipeline.r2 import get_mirror

log = logging.getLogger(__name__)

_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Snapshot:
    source_id: str
    fetched_at: datetime
    sha256: str
    path: Path
    size_bytes: int
    url: str | None = None
    content_type: str | None = None
    new_content: bool = True  # False when identical to the previous snapshot of this source
    good: bool = False  # True once parse() succeeded on it

    def to_json(self, root: Path) -> dict[str, Any]:
        """Manifest form. A path inside `root` is stored relative to it; anything else stays as it is."""
        data = asdict(self)
        data["fetched_at"] = self.fetched_at.isoformat()
        data["path"] = (
            self.path.relative_to(root).as_posix() if self.path.is_relative_to(root) else str(self.path)
        )
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any], root: Path) -> Snapshot:
        return cls(
            **{
                **data,
                "fetched_at": datetime.fromisoformat(data["fetched_at"]),
                "path": _existing_form(resolve_path(data["path"], root, data["source_id"])),
            }
        )


def resolve_path(stored: str, root: Path, source_id: str) -> Path:
    """Turn a manifest path into a real one under `root`.

    Relative paths are joined to `root`. An absolute path comes from an older manifest written on another
    mount point (host vs Docker): take the part from `<source_id>/` on and put it under `root`.
    """
    path = Path(stored)
    if not path.is_absolute():
        return root / path
    parts = path.parts
    if source_id in parts:
        return root.joinpath(*parts[len(parts) - 1 - parts[::-1].index(source_id) :])
    return path


def _existing_form(path: Path) -> Path:
    """A manifest names the plain object; after `compact_objects` only `<path>.gz` is on disk."""
    packed = path.with_name(path.name + ".gz")
    return packed if not path.exists() and packed.exists() else path


def ensure_local(path: Path) -> Path:
    """The path of an object on disk: downloads it from R2 when it was evicted (plain or `.gz` form)."""
    mirror = get_mirror()
    if mirror is None:
        return path
    for candidate in (path, path.with_name(path.name + ".gz")):
        if mirror.fetch(candidate):
            return candidate
    return path


def object_path(objects_dir: Path, sha: str, suffix: str) -> Path:
    """Where an object lives: `<objects_dir>/<sha[:2]>/<sha><suffix>`."""
    return objects_dir / sha[:2] / f"{sha}{suffix}"


def stored_object(objects_dir: Path, sha: str, suffix: str) -> Path:
    """The object as it is on disk: the plain file, or its gzipped form when only that exists."""
    plain = object_path(objects_dir, sha, suffix)
    packed = plain.with_name(plain.name + ".gz")
    if not plain.exists() and not packed.exists():
        return ensure_local(plain)
    return packed if not plain.exists() else plain


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class SnapshotStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _source_dir(self, source_id: str) -> Path:
        return self.root / source_id

    def _manifest(self, source_id: str) -> Path:
        return self._source_dir(source_id) / "manifest.jsonl"

    def save(
        self,
        source_id: str,
        content: bytes,
        *,
        suffix: str = ".bin",
        url: str | None = None,
        content_type: str | None = None,
        fetched_at: datetime | None = None,
        compress: bool = False,
    ) -> Snapshot:
        """With `compress`, the object is kept as `<sha256><suffix>.gz`; the sha256 is of `content`."""
        if compress:
            sha = self.put_object(source_id, content, suffix=suffix, compress=True)
            target = stored_object(self._source_dir(source_id) / "objects", sha, suffix)
            return self._record(source_id, sha, target, url, content_type, fetched_at)
        tmp_dir = self._source_dir(source_id) / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=tmp_dir, delete=False) as fh:
            fh.write(content)
            tmp = Path(fh.name)
        return self.save_file(
            source_id, tmp, suffix=suffix, url=url, content_type=content_type, fetched_at=fetched_at
        )

    def save_file(
        self,
        source_id: str,
        file: Path,
        *,
        suffix: str = ".bin",
        url: str | None = None,
        content_type: str | None = None,
        fetched_at: datetime | None = None,
    ) -> Snapshot:
        """Move `file` into the store (large downloads are written to disk first, then saved)."""
        sha, target = self._put_object(source_id, file, suffix)
        return self._record(source_id, sha, target, url, content_type, fetched_at)

    def _record(
        self,
        source_id: str,
        sha: str,
        target: Path,
        url: str | None,
        content_type: str | None,
        fetched_at: datetime | None,
    ) -> Snapshot:
        """Append the manifest line for an object already in the store."""
        history = self.history(source_id)  # not latest(): only the hash is needed, not the object itself
        previous = history[-1] if history else None
        snap = Snapshot(
            source_id=source_id,
            fetched_at=fetched_at or datetime.now(UTC),
            sha256=sha,
            path=target,
            size_bytes=target.stat().st_size,
            url=url,
            content_type=content_type,
            new_content=previous is None or previous.sha256 != sha,
        )
        with self._manifest(source_id).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(snap.to_json(self.root), ensure_ascii=False) + "\n")
        self._push_manifest(source_id)
        return snap

    def _push_manifest(self, source_id: str) -> None:
        mirror = get_mirror()
        if mirror is not None:
            mirror.push_manifest(source_id, self._manifest(source_id))

    def put_object(
        self, source_id: str, content: bytes, *, suffix: str = ".bin", compress: bool = False
    ) -> str:
        """Store raw bytes as an object without a manifest line; returns the sha256.

        For parts of a snapshot (e.g. the pages of a tiled download). Only the snapshot that refers to them
        is recorded in the manifest, so `latest()` and change detection see one entry per fetch.
        With `compress`, the bytes are kept gzipped as `<sha256><suffix>.gz`; the sha256 is of `content`.
        """
        if compress:
            sha = hashlib.sha256(content).hexdigest()
            objects_dir = self._source_dir(source_id) / "objects"
            if not stored_object(objects_dir, sha, suffix).exists():
                target = object_path(objects_dir, sha, suffix + ".gz")
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp = target.with_name(target.name + ".tmp")
                tmp.write_bytes(gzip.compress(content, mtime=0))
                tmp.replace(target)
                self._push(target)
            return sha
        tmp_dir = self._source_dir(source_id) / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=tmp_dir, delete=False) as fh:
            fh.write(content)
            tmp = Path(fh.name)
        sha, _ = self._put_object(source_id, tmp, suffix)
        return sha

    def _put_object(self, source_id: str, file: Path, suffix: str) -> tuple[str, Path]:
        sha = sha256_file(file)
        target = object_path(self._source_dir(source_id) / "objects", sha, suffix)
        if target.exists():
            file.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(file, target)
            self._push(target)
        return sha, target

    def _push(self, target: Path) -> None:
        mirror = get_mirror()
        if mirror is not None:
            mirror.push(target)

    def discard(self, snapshot: Snapshot) -> None:
        """Take a snapshot that turned out unusable out of the manifest, so `latest()` is the one before it.

        Its object stays: the same content may belong to an older, good line."""
        kept = [
            s
            for s in self.history(snapshot.source_id)
            if (s.sha256, s.fetched_at) != (snapshot.sha256, snapshot.fetched_at)
        ]
        self._write_manifest(snapshot.source_id, kept)

    def drop_old_objects(self, source_id: str, *, keep: int) -> int:
        """Delete the objects of all but the `keep` newest contents, on disk and in R2; returns how many.

        For large extracts that are fetched again and again. The files derived from an object (cuts, parsed
        tables: the same sha256 prefix) go with it. The manifest keeps every line. The newest good snapshot is
        never deleted. A failed delete is logged and leaves the file for the next call.
        """
        history = self.history(source_id)
        newest = list(dict.fromkeys(s.sha256 for s in reversed(history)))
        wanted = set(newest[:keep]) | {s.sha256 for s in [s for s in history if s.good][-1:]}
        mirror = get_mirror()
        dropped = 0
        for snap in {s.sha256: s for s in history if s.sha256 not in wanted}.values():
            files = list(snap.path.parent.glob(f"{snap.sha256}*"))
            try:
                if mirror is not None:
                    mirror.delete(snap.path)
                for file in files:
                    file.unlink(missing_ok=True)
            except Exception as exc:
                log.warning("could not delete the old %s object %s: %s", source_id, snap.sha256[:12], exc)
                continue
            dropped += bool(files)
        return dropped

    def compact_objects(self, source_id: str, suffix: str) -> tuple[int, int, int]:
        """Gzip every plain `<suffix>` object of a source in place; returns (files, bytes before, after).

        The gzipped file is written next to the plain one and the plain one is removed only after that, so an
        interrupted run leaves every object readable. Run it while no job reads this source.
        """
        files = before = after = 0
        for plain in sorted((self._source_dir(source_id) / "objects").glob(f"*/*{suffix}")):
            packed = plain.with_name(plain.name + ".gz")
            if not packed.exists():
                tmp = packed.with_name(packed.name + ".tmp")
                tmp.write_bytes(gzip.compress(plain.read_bytes(), mtime=0))
                tmp.replace(packed)
            files += 1
            before += plain.stat().st_size
            after += packed.stat().st_size
            plain.unlink()
        return files, before, after

    def history(self, source_id: str) -> list[Snapshot]:
        """All manifest lines. Paths may point at evicted objects; `latest()` makes its answer local."""
        manifest = self._manifest(source_id)
        if not manifest.exists():
            return []
        lines = manifest.read_text(encoding="utf-8").splitlines()
        return [Snapshot.from_json(json.loads(line), self.root) for line in lines if line.strip()]

    def _local(self, snap: Snapshot | None) -> Snapshot | None:
        """The snapshot with its object on disk (downloaded from R2 when it was evicted)."""
        return replace(snap, path=ensure_local(snap.path)) if snap is not None else None

    def latest(self, source_id: str) -> Snapshot | None:
        history = self.history(source_id)
        return self._local(history[-1] if history else None)

    def latest_good(self, source_id: str) -> Snapshot | None:
        good = [s for s in self.history(source_id) if s.good]
        return self._local(good[-1] if good else None)

    def current(self, source_id: str) -> Snapshot | None:
        """The snapshot to read: the newest that parsed, or the newest at all when none was ever checked.

        A newer one that is still being parsed (the other worker) or never did is passed over and logged.
        """
        good = self.latest_good(source_id)
        if good is None:
            return self.latest(source_id)
        newest = self.history(source_id)[-1]
        if newest.fetched_at > good.fetched_at:
            log.warning(
                "%s: reading the good version of %s; the newer one of %s has not parsed",
                source_id,
                good.fetched_at.date(),
                newest.fetched_at.date(),
            )
        return good

    def mark_good(self, snapshot: Snapshot) -> Snapshot:
        """Record that parse() succeeded on this snapshot, so it can serve as a fallback later."""
        history = self.history(snapshot.source_id)
        updated = replace(snapshot, good=True)
        self._write_manifest(
            snapshot.source_id,
            [
                updated if (s.sha256, s.fetched_at) == (snapshot.sha256, snapshot.fetched_at) else s
                for s in history
            ],
        )
        return updated

    def _write_manifest(self, source_id: str, snapshots: list[Snapshot]) -> None:
        manifest = self._manifest(source_id)
        tmp = manifest.with_suffix(".tmp")
        lines = [s.to_json(self.root) for s in snapshots]
        tmp.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8")
        tmp.replace(manifest)
        self._push_manifest(source_id)
