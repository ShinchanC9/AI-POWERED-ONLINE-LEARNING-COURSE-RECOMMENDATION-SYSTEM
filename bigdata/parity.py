"""Row-level parity between a reference dataset and a candidate produced by Spark.

Parity means: same columns and compatible types, same key set, no new duplicate or null keys,
and equal values per key (numbers within the dataset's tolerance, everything else exactly,
null = null, NaN = NaN). Row order is ignored. A report that merely finds two files with the
same row count does not pass.

    python -m bigdata.parity <dataset> --reference ref.parquet --candidate cand.parquet [--report out.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import polars as pl

from bigdata.datasets import DATASETS

_SUFFIX = "__candidate"


@dataclass
class ColumnDiff:
    column: str
    mismatches: int
    nulls_reference: int
    nulls_candidate: int
    sample: list[dict] = field(default_factory=list)


@dataclass
class ParityReport:
    dataset: str
    keys: list[str]
    rows_reference: int
    rows_candidate: int
    duplicate_keys_reference: int
    duplicate_keys_candidate: int
    null_keys_reference: int
    null_keys_candidate: int
    missing_in_candidate: int
    unexpected_in_candidate: int
    missing_columns: list[str]
    extra_columns: list[str]
    type_mismatches: dict[str, list[str]]
    column_diffs: list[ColumnDiff]
    sample_missing: list[dict] = field(default_factory=list)
    sample_unexpected: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (self.rows_reference == self.rows_candidate
                and self.duplicate_keys_candidate == self.duplicate_keys_reference
                and self.null_keys_candidate == self.null_keys_reference
                and self.missing_in_candidate == 0 and self.unexpected_in_candidate == 0
                and not self.missing_columns and not self.extra_columns and not self.type_mismatches
                and all(d.mismatches == 0 for d in self.column_diffs))

    def to_dict(self) -> dict:
        return {"passed": self.passed, **asdict(self)}


def _family(dtype: pl.DataType) -> str:
    if dtype.is_integer():
        return "integer"
    if dtype.is_float() or dtype.is_decimal():
        return "float"
    if dtype in (pl.String, pl.Categorical, pl.Enum) or isinstance(dtype, (pl.Categorical, pl.Enum)):
        return "string"
    if dtype == pl.Boolean:
        return "boolean"
    if dtype.is_temporal():
        return "temporal"
    return str(dtype.base_type())


def _jsonable(rows: list[dict]) -> list[dict]:
    return json.loads(json.dumps(rows, default=str))


def _equal_expr(a: str, b: str, family: str, abs_tol: float, rel_tol: float) -> pl.Expr:
    if family in ("integer", "float"):
        x, y = pl.col(a).cast(pl.Float64), pl.col(b).cast(pl.Float64)
        both_null = x.is_null() & y.is_null()
        both_nan = (x.is_nan() & y.is_nan()).fill_null(False)
        close = ((x - y).abs() <= abs_tol + rel_tol * pl.max_horizontal(x.abs(), y.abs())).fill_null(False)
        return both_null | both_nan | close
    return pl.col(a).eq_missing(pl.col(b))


def compare(reference: pl.DataFrame, candidate: pl.DataFrame, keys: list[str] | tuple[str, ...], *,
            dataset: str = "", abs_tol: float = 0.0, rel_tol: float = 0.0, sample: int = 5) -> ParityReport:
    keys = list(keys)
    for name, df in (("reference", reference), ("candidate", candidate)):
        absent = [k for k in keys if k not in df.columns]
        if absent:
            raise ValueError(f"{name} lacks key column(s) {absent}")

    ref_cols, cand_cols = set(reference.columns), set(candidate.columns)
    common = [c for c in reference.columns if c in cand_cols and c not in keys]
    type_mismatches = {}
    for c in [*keys, *common]:
        fr, fc = _family(reference.schema[c]), _family(candidate.schema[c])
        if fr != fc:
            type_mismatches[c] = [str(reference.schema[c]), str(candidate.schema[c])]

    # Keys are compared as strings when their types differ, so a type problem is reported once
    # (above) instead of turning every row into a missing/unexpected key.
    if any(k in type_mismatches for k in keys):
        as_str = [pl.col(k).cast(pl.String) for k in keys]
        reference, candidate = reference.with_columns(as_str), candidate.with_columns(as_str)
    key_ref, key_cand = reference.select(keys), candidate.select(keys)

    def dup(df: pl.DataFrame) -> int:
        return int(df.select(keys).is_duplicated().sum())

    def null_keys(df: pl.DataFrame) -> int:
        return int(df.select(pl.any_horizontal(pl.col(k).is_null() for k in keys)).to_series().sum())

    missing = key_ref.join(key_cand, on=keys, how="anti", nulls_equal=True)
    unexpected = key_cand.join(key_ref, on=keys, how="anti", nulls_equal=True)

    joined = reference.select([*keys, *common]).join(
        candidate.select([*keys, *common]), on=keys, how="inner", nulls_equal=True, suffix=_SUFFIX)
    diffs = []
    for c in common:
        a, b = c, c + _SUFFIX
        fam = _family(reference.schema[c])
        if c in type_mismatches:       # still compare values, on the closest common footing
            numeric = {fam, _family(candidate.schema[c])} <= {"integer", "float"}
            fam = "float" if numeric else "string"
            if fam == "string":
                joined = joined.with_columns(pl.col(a).cast(pl.String), pl.col(b).cast(pl.String))
        bad = joined.filter(~_equal_expr(a, b, fam, abs_tol, rel_tol))
        diffs.append(ColumnDiff(
            column=c, mismatches=bad.height,
            nulls_reference=int(reference[c].null_count()), nulls_candidate=int(candidate[c].null_count()),
            sample=_jsonable(bad.select([*keys, pl.col(a).alias("reference"), pl.col(b).alias("candidate")])
                             .head(sample).to_dicts())))

    return ParityReport(
        dataset=dataset, keys=keys,
        rows_reference=reference.height, rows_candidate=candidate.height,
        duplicate_keys_reference=dup(reference), duplicate_keys_candidate=dup(candidate),
        null_keys_reference=null_keys(reference), null_keys_candidate=null_keys(candidate),
        missing_in_candidate=missing.height, unexpected_in_candidate=unexpected.height,
        missing_columns=sorted(ref_cols - cand_cols), extra_columns=sorted(cand_cols - ref_cols),
        type_mismatches=type_mismatches, column_diffs=diffs,
        sample_missing=_jsonable(missing.head(sample).to_dicts()),
        sample_unexpected=_jsonable(unexpected.head(sample).to_dicts()),
    )


def compare_dataset(name: str, reference: pl.DataFrame, candidate: pl.DataFrame) -> ParityReport:
    spec = DATASETS[name]
    return compare(reference, candidate, spec.keys, dataset=name, abs_tol=spec.abs_tol, rel_tol=spec.rel_tol)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", choices=sorted(DATASETS))
    ap.add_argument("--reference", type=Path, required=True)
    ap.add_argument("--candidate", type=Path, required=True)
    ap.add_argument("--report", type=Path)
    args = ap.parse_args(argv)
    report = compare_dataset(args.dataset, pl.read_parquet(args.reference), pl.read_parquet(args.candidate))
    out = json.dumps(report.to_dict(), indent=2, ensure_ascii=False)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(out, encoding="utf-8")
    print(f"{args.dataset}: {'PASS' if report.passed else 'FAIL'} "
          f"({report.rows_reference} reference rows, {report.rows_candidate} candidate rows)")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
