"""Raw layer: immutable, content-addressed snapshots of the source archives.

data/raw/<source_key>/<sha256[:12]>/
    source.zip      exact copy of the downloaded archive
    <member>.csv    extracted members (only the expected CSV files)
    manifest.json   checksums, sizes, provenance, licence

Archives are untrusted input: member names, types, sizes and compression
ratios are checked before anything is written, and nothing is executed.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .sources import DatasetSource

MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100


class RawIngestError(ValueError):
    """Raised when an archive fails the safety or contract checks."""


@dataclass(frozen=True)
class RawVersion:
    source_key: str
    version_tag: str
    sha256: str
    path: Path
    manifest: dict

    def member_path(self, name: str) -> Path:
        return self.path / name


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_member(info: zipfile.ZipInfo, allowed: set[str]) -> None:
    name = info.filename
    if name not in allowed:
        raise RawIngestError(f"unexpected archive member {name!r}; expected only {sorted(allowed)}")
    if "/" in name or "\\" in name or ".." in name or Path(name).is_absolute():
        raise RawIngestError(f"unsafe member path {name!r}")
    if not name.lower().endswith(".csv"):
        raise RawIngestError(f"member {name!r} is not a CSV file")
    if info.file_size > MAX_MEMBER_BYTES:
        raise RawIngestError(f"member {name!r} is too large ({info.file_size} bytes)")
    if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
        raise RawIngestError(f"member {name!r} has a suspicious compression ratio")


def _make_read_only(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)


def load_existing(raw_root: Path, source: DatasetSource, sha: str) -> RawVersion | None:
    path = raw_root / source.key / sha[:12]
    manifest_path = path / "manifest.json"
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("archive", {}).get("sha256") != sha:
        raise RawIngestError(f"raw snapshot {path} exists with a different checksum")
    return RawVersion(source.key, sha[:12], sha, path, manifest)


def snapshot(source: DatasetSource, archive: Path, raw_root: Path) -> RawVersion:
    """Create (or reuse) the immutable raw snapshot of ``archive``."""
    archive = Path(archive)
    if not archive.is_file():
        raise RawIngestError(f"archive not found: {archive}")
    sha = sha256_file(archive)
    existing = load_existing(raw_root, source, sha)
    if existing is not None:
        return existing

    allowed = set(source.members) | set(source.archived_members)
    with zipfile.ZipFile(archive) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        for info in infos:
            _check_member(info, allowed)
        missing = set(source.members) - {i.filename for i in infos}
        if missing:
            raise RawIngestError(f"archive is missing required members: {sorted(missing)}")

        source_dir = raw_root / source.key
        source_dir.mkdir(parents=True, exist_ok=True)
        staging = source_dir / f".staging-{uuid.uuid4().hex[:8]}"
        staging.mkdir()
        try:
            shutil.copy2(archive, staging / "source.zip")
            members = []
            for info in infos:
                target = staging / info.filename
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                members.append({
                    "name": info.filename,
                    "bytes": target.stat().st_size,
                    "sha256": sha256_file(target),
                    "role": "input" if info.filename in source.members else "archived",
                })
            manifest = {
                "source": {
                    "key": source.key, "title": source.title, "kaggle_ref": source.kaggle_ref,
                    "url": source.url, "license": source.license, "collected": source.collected,
                    "notes": source.notes,
                },
                "archive": {"original_name": archive.name, "bytes": archive.stat().st_size, "sha256": sha},
                "members": members,
                "ingested_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            (staging / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            for f in staging.iterdir():
                _make_read_only(f)
            final = source_dir / sha[:12]
            staging.rename(final)
        except BaseException:
            shutil.rmtree(staging, onexc=_force_remove)
            raise
    return RawVersion(source.key, sha[:12], sha, final, manifest)


def _force_remove(func, path, _exc):  # pragma: no cover - cleanup helper
    os.chmod(path, stat.S_IWRITE)
    func(path)
