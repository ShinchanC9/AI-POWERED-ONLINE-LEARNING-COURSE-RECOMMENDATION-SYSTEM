"""Checks the controlled publish applies before anything touches PostgreSQL."""
import re
from pathlib import Path

import pytest

from bigdata.pg_spark_role import bootstrap
from bigdata.publish import validate_manifest

GOOD = {"spark_run_id": "spark-20261218T062819Z", "rows": {"domain_sentiment": 12, "skill_summary": 6148}}


def test_valid_manifest():
    assert validate_manifest(GOOD) == ("spark-20261218T062819Z", GOOD["rows"])


@pytest.mark.parametrize("bad", [
    {**GOOD, "spark_run_id": "20261218"},
    {**GOOD, "spark_run_id": "spark-20261218T062819Z; DROP TABLE x"},
    {**GOOD, "rows": {}},
    {**GOOD, "rows": {"Domain": 1}},
    {**GOOD, "rows": {"a; DROP TABLE courses": 1}},
    {**GOOD, "rows": {"ok": -1}},
    {**GOOD, "rows": {"ok": "12"}},
])
def test_rejected_manifests(bad):
    with pytest.raises(ValueError):
        validate_manifest(bad)


def test_spark_role_rejects_short_password():
    with pytest.raises(ValueError):
        bootstrap("short", "unused")


def test_publish_job_table_names_match_hive_script():
    root = Path(__file__).resolve().parents[2]
    hql = (root / "bigdata" / "hive" / "analytics.hql").read_text(encoding="utf-8")
    sh = (root / "bigdata" / "scripts" / "publish.sh").read_text(encoding="utf-8")
    created = set(re.findall(r"CREATE EXTERNAL TABLE analytics\.(\w+)", hql))
    listed = set(re.search(r"TABLES=\(([^)]*)\)", sh).group(1).split())
    assert created == listed and len(created) == 5
