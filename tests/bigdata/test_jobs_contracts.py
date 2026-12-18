"""The Spark jobs read raw files with the same column contract as the existing pipeline."""
import importlib.util
import re
from pathlib import Path

from pipeline import contracts as pipeline_contracts

JOBS = Path(__file__).resolve().parents[2] / "bigdata" / "jobs"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, JOBS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_raw_headers_match_pipeline_contracts():
    raw = _load("contracts").RAW_SOURCES
    assert list(raw["coursera_courses_2021"]["columns"]) == pipeline_contracts.COURSE_COLUMNS
    assert list(raw["coursera_reviews_100k"]["columns"]) == pipeline_contracts.REVIEW_COLUMNS


def test_bronze_names_are_plain_identifiers():
    raw = _load("contracts").RAW_SOURCES
    for spec in raw.values():
        names = [*spec["columns"].values(), spec["table"]]
        assert all(re.fullmatch(r"[a-z][a-z0-9_]*", n) for n in names), names
        assert len(set(spec["columns"].values())) == len(spec["columns"])


def test_raw_members_are_the_manifest_inputs():
    raw = _load("contracts").RAW_SOURCES
    root = Path(__file__).resolve().parents[2] / "data" / "raw"
    import json
    for source, spec in raw.items():
        manifests = list((root / source).glob("*/manifest.json"))
        if not manifests:  # data is local only; nothing to compare on a fresh clone
            continue
        inputs = {m["name"] for p in manifests for m in json.loads(p.read_text("utf-8"))["members"]
                  if m["role"] == "input"}
        assert inputs == {spec["member"]}
