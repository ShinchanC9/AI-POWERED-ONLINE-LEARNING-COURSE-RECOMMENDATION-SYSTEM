"""Check a Spark curated run against the references of the existing implementation.

    python -m bigdata.check_parity artifacts/bigdata/curated/<spark_run_id>

The folder is what bigdata/scripts/curate.sh copies back from HDFS: one sub-folder of Parquet
part files per dataset, plus run.json naming the reference run. Writes parity.json next to it
and exits non-zero unless every dataset passes (bigdata/parity.py defines "passes").
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl

from bigdata.parity import compare_dataset
from bigdata.reference import load_reference

# course_aspects is produced by the GPU themes step, not by the Spark pipeline: out of scope.
CHECKED = ("courses", "course_skills", "categories", "reviews", "course_review_stats", "course_sentiment")


def main(argv: list[str]) -> int:
    root = Path(argv[0])
    run = json.loads((root / "run.json").read_text(encoding="utf-8"))
    results, ok = {}, True
    for name in CHECKED:
        candidate = pl.read_parquet(root / name / "*.parquet")
        report = compare_dataset(name, load_reference(name, run["reference_run_id"]), candidate)
        results[name] = report.to_dict()
        ok &= report.passed
        bad = [f"{d.column}={d.mismatches}" for d in report.column_diffs if d.mismatches]
        print(f"{'PASS' if report.passed else 'FAIL'} {name:20s} reference {report.rows_reference:>7} "
              f"spark {report.rows_candidate:>7}  missing {report.missing_in_candidate} "
              f"unexpected {report.unexpected_in_candidate}"
              + (f"  type {report.type_mismatches}" if report.type_mismatches else "")
              + (f"  cols {report.missing_columns}/{report.extra_columns}"
                 if report.missing_columns or report.extra_columns else "")
              + (f"  mismatches {', '.join(bad)}" if bad else ""))
    (root / "parity.json").write_text(json.dumps(
        {"spark_run_id": run["run_id"], "reference_run_id": run["reference_run_id"], "passed": ok,
         "datasets": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
