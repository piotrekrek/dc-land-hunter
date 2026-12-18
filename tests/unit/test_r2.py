from __future__ import annotations

import gzip
import hashlib
import os
import time
from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from dclh_pipeline.r2 import (
    ObjectMirror,
    RemoteStore,
    is_object_name,
    iter_objects,
    key_for,
    migrate,
    set_mirror,
)
from dclh_pipeline.snapshots import SnapshotStore, stored_object

BUCKET = "dc-land-test"


@pytest.fixture
def remote() -> Iterator[RemoteStore]:
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield RemoteStore(client, BUCKET)


def _mirror(remote: RemoteStore, cap: int = 10**9, grace: int = 0) -> ObjectMirror:
    mirror = ObjectMirror(remote, cap, grace_seconds=grace)
    set_mirror(mirror)
    return mirror


def _keys(remote: RemoteStore) -> set[str]:
    listing = remote.client.list_objects_v2(Bucket=BUCKET).get("Contents", [])
    return {o["Key"] for o in listing}


def test_object_names() -> None:
    sha = "a" * 64
    assert (
        is_object_name(f"{sha}.zip") and is_object_name(f"{sha}.json.gz") and is_object_name(f"{sha}.osm.pbf")
    )
    assert not is_object_name(f"{sha}.power-7eb796b6.osm.pbf")  # derived cut
    assert not is_object_name(f"{sha}.gml.gz.properties") and not is_object_name(f"{sha}.gfs")
    assert not is_object_name("manifest.jsonl") and not is_object_name(f"{sha}.zip.1234.tmp")
    assert key_for(Path(f"/x/raw/egib/objects/aa/{sha}.gml.gz")) == f"egib/objects/aa/{sha}.gml.gz"
    assert key_for(Path("/x/raw/egib/manifest.jsonl")) is None


def test_write_goes_to_r2_under_the_same_key(remote: RemoteStore, tmp_path: Path) -> None:
    _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("prg", b"payload", suffix=".zip")
    key = f"prg/objects/{snap.sha256[:2]}/{snap.sha256}.zip"
    assert _keys(remote) == {key, "prg/manifest.jsonl"}
    info = remote.head(key)
    assert info is not None and info.size == 7
    assert info.sha256 == hashlib.sha256(b"payload").hexdigest()  # sha256 of the stored bytes


def test_gzipped_object_keeps_name_hash_and_stores_gz_bytes(remote: RemoteStore, tmp_path: Path) -> None:
    _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    sha = store.put_object("egib", b"<gml/>" * 50, suffix=".gml", compress=True)
    key = f"egib/objects/{sha[:2]}/{sha}.gml.gz"
    info = remote.head(key)
    assert (
        info is not None and info.sha256 == hashlib.sha256(gzip.compress(b"<gml/>" * 50, mtime=0)).hexdigest()
    )


def test_read_through_downloads_an_evicted_object(remote: RemoteStore, tmp_path: Path) -> None:
    mirror = _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("prg", b"payload", suffix=".zip")
    snap.path.unlink()
    again = SnapshotStore(tmp_path / "raw").latest("prg")
    assert again is not None and again.path.read_bytes() == b"payload"
    # stored_object (EGiB pages) goes through the same path
    sha = store.put_object("egib", b"<gml/>", suffix=".gml", compress=True)
    page = stored_object(tmp_path / "raw" / "egib" / "objects", sha, ".gml")
    page.unlink()
    assert stored_object(tmp_path / "raw" / "egib" / "objects", sha, ".gml").read_bytes() == gzip.compress(
        b"<gml/>", mtime=0
    )
    assert mirror.fetch(tmp_path / "raw" / "prg" / "objects" / "zz" / ("0" * 64 + ".zip")) is False


def test_without_a_mirror_a_missing_object_stays_missing(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("prg", b"payload", suffix=".zip")
    snap.path.unlink()
    latest = store.latest("prg")
    assert latest is not None and not latest.path.exists()


def test_eviction_is_lru_and_respects_the_cap(remote: RemoteStore, tmp_path: Path) -> None:
    mirror = _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    snaps = [store.save("prg", bytes([i]) * 100, suffix=".bin") for i in range(4)]
    now = time.time()
    for age, snap in zip((400, 300, 200, 100), snaps, strict=True):  # snaps[0] is the oldest
        os.utime(snap.path, (now - age, now - age))
    os.utime(snaps[0].path, (now, now))  # ... until it is read again: now it is the newest
    freed = mirror.trim(tmp_path / "raw", cap_bytes=250)
    assert freed == 200
    assert [p.exists() for p in (s.path for s in snaps)] == [True, False, False, True]


def test_eviction_never_deletes_what_r2_does_not_hold(remote: RemoteStore, tmp_path: Path) -> None:
    mirror = _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("prg", b"x" * 100, suffix=".bin")
    key = key_for(snap.path)
    assert key is not None
    remote.delete(key)  # e.g. the upload failed
    assert mirror.trim(tmp_path / "raw", cap_bytes=0) == 0 and snap.path.exists()
    # a copy with another size or without a hash is not a confirmation either
    remote.client.put_object(Bucket=BUCKET, Key=key, Body=b"x" * 100)
    assert mirror.trim(tmp_path / "raw", cap_bytes=0) == 0 and snap.path.exists()


def test_recently_used_objects_are_kept(remote: RemoteStore, tmp_path: Path) -> None:
    mirror = _mirror(remote, grace=3600)
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("prg", b"x" * 100, suffix=".bin")
    assert mirror.trim(tmp_path / "raw", cap_bytes=0) == 0 and snap.path.exists()


def test_failed_upload_is_logged_and_the_file_stays(remote: RemoteStore, tmp_path: Path) -> None:
    broken = RemoteStore(remote.client, "no-such-bucket")
    _mirror(broken)
    snap = SnapshotStore(tmp_path / "raw").save("prg", b"payload", suffix=".zip")
    assert snap.path.read_bytes() == b"payload"  # the search goes on


def test_derived_files_are_not_uploaded_or_evicted(remote: RemoteStore, tmp_path: Path) -> None:
    mirror = _mirror(remote)
    store = SnapshotStore(tmp_path / "raw")
    snap = store.save("osm_power", b"pbf", suffix=".osm.pbf")
    cut = snap.path.with_name(snap.path.name.replace(".osm.pbf", ".power-ab12.osm.pbf"))
    cut.write_bytes(b"cut")
    assert cut not in set(iter_objects(tmp_path / "raw"))
    mirror.trim(tmp_path / "raw", cap_bytes=0)
    assert cut.exists() and not snap.path.exists()


def _populate(root: Path, n: int = 5) -> list[Path]:
    store = SnapshotStore(root)  # no mirror: this is the state before the migration
    return [store.save("bdot10k", f"zip-{i}".encode() * 50, suffix=".zip").path for i in range(n)]


def test_migration_uploads_verifies_then_frees(remote: RemoteStore, tmp_path: Path) -> None:
    root = tmp_path / "raw"
    paths = _populate(root)
    mirror = ObjectMirror(remote, cache_bytes=300, grace_seconds=0)
    verified, errors, freed = migrate(mirror, root, workers=2)
    assert (verified, errors) == (5, [])
    assert len(_keys(remote)) == 5 + 1  # + manifest
    assert all(remote.head(key_for(p) or "") is not None for p in paths)
    assert freed > 0 and sum(p.stat().st_size for p in paths if p.exists()) <= 300
    # the freed ones come back on demand
    set_mirror(mirror)
    latest = SnapshotStore(root).latest("bdot10k")
    assert latest is not None and latest.path.exists()


def test_migration_keeps_everything_when_one_upload_fails(
    remote: RemoteStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "raw"
    paths = _populate(root)
    mirror = ObjectMirror(remote, cache_bytes=0, grace_seconds=0)
    real = remote.upload

    def flaky(path: Path, key: str, sha256: str | None = None):  # type: ignore[no-untyped-def]
        if path == paths[2]:
            raise OSError("boom")
        return real(path, key, sha256)

    monkeypatch.setattr(remote, "upload", flaky)
    verified, errors, freed = migrate(mirror, root, workers=1)
    assert verified == 4 and len(errors) == 1 and freed == 0
    assert all(p.exists() for p in paths)


def test_migration_detects_a_corrupt_remote_copy(remote: RemoteStore, tmp_path: Path) -> None:
    root = tmp_path / "raw"
    paths = _populate(root, 1)
    key = key_for(paths[0])
    assert key is not None
    remote.client.put_object(Bucket=BUCKET, Key=key, Body=b"truncated", Metadata={"sha256": "0" * 64})
    size = paths[0].stat().st_size
    verified, errors, freed = migrate(ObjectMirror(remote, 0, grace_seconds=0), root)
    assert (verified, errors, freed) == (1, [], size)  # re-uploaded, verified, then freed
    info = remote.head(key)
    assert info is not None and info.size == size and info.sha256 == hashlib.sha256(b"zip-0" * 50).hexdigest()


def test_prune_keeps_the_newest_dumps(remote: RemoteStore) -> None:
    for day in range(1, 6):
        remote.put_bytes(f"backups/dclh-nightly-2026120{day}-0715.dump", b"x")
    remote.put_bytes("egib/objects/aa/keep.bin", b"x")  # another folder is never touched
    removed = remote.prune("backups/", keep=2)
    assert removed == [f"backups/dclh-nightly-2026120{d}-0715.dump" for d in (3, 2, 1)]
    assert _keys(remote) == {
        "backups/dclh-nightly-20261205-0715.dump",
        "backups/dclh-nightly-20261204-0715.dump",
        "egib/objects/aa/keep.bin",
    }
