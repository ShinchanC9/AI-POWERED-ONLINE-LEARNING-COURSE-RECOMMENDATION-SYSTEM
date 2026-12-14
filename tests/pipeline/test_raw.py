import json
import os

import pytest

from pipeline.raw import RawIngestError, sha256_file, snapshot
from pipeline.sources import COURSES, REVIEWS
from tests.conftest import COURSE_HEADER, make_zip


def test_snapshot_writes_manifest_and_checksums(courses_zip, tmp_path):
    rv = snapshot(COURSES, courses_zip, tmp_path / "raw")
    assert rv.sha256 == sha256_file(courses_zip)
    assert rv.path.name == rv.sha256[:12]
    manifest = json.loads((rv.path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"]["license"] == COURSES.license
    member = manifest["members"][0]
    assert member["name"] == "Coursera.csv"
    assert member["sha256"] == sha256_file(rv.path / "Coursera.csv")
    assert sha256_file(rv.path / "source.zip") == rv.sha256


def test_snapshot_files_are_read_only(courses_zip, tmp_path):
    rv = snapshot(COURSES, courses_zip, tmp_path / "raw")
    for f in rv.path.iterdir():
        assert not os.access(f, os.W_OK), f"{f.name} should be read-only"


def test_snapshot_is_idempotent(courses_zip, tmp_path):
    a = snapshot(COURSES, courses_zip, tmp_path / "raw")
    b = snapshot(COURSES, courses_zip, tmp_path / "raw")
    assert a.path == b.path
    assert len([p for p in (tmp_path / "raw" / COURSES.key).iterdir()]) == 1


def test_archived_member_is_kept_but_marked(reviews_zip, tmp_path):
    rv = snapshot(REVIEWS, reviews_zip, tmp_path / "raw")
    roles = {m["name"]: m["role"] for m in rv.manifest["members"]}
    assert roles == {"reviews_by_course.csv": "input", "reviews.csv": "archived"}


@pytest.mark.parametrize("member", ["../evil.csv", "nested/Coursera.csv", "macro.xlsm", "unexpected.csv"])
def test_rejects_unsafe_or_unexpected_members(tmp_path, member):
    z = make_zip(tmp_path / "bad.zip", {"Coursera.csv": [COURSE_HEADER], member: b"x"})
    with pytest.raises(RawIngestError):
        snapshot(COURSES, z, tmp_path / "raw")
    assert not any((tmp_path / "raw" / COURSES.key).glob("[!.]*")), "nothing may be published"


def test_rejects_archive_missing_required_member(tmp_path):
    z = make_zip(tmp_path / "bad.zip", {"reviews.csv": [["Id", "Review", "Label"]]})
    with pytest.raises(RawIngestError, match="missing required"):
        snapshot(REVIEWS, z, tmp_path / "raw")


def test_rejects_compression_bomb(tmp_path):
    z = make_zip(tmp_path / "bomb.zip", {"Coursera.csv": b"a" * 5_000_000})
    with pytest.raises(RawIngestError, match="compression ratio"):
        snapshot(COURSES, z, tmp_path / "raw")
