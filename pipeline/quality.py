"""Data quality checks. Every check yields a QualityResult that is logged and
stored in the data_quality_results table; error-severity failures stop the run
before anything is published."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

import polars as pl

Severity = Literal["error", "warning", "info"]


@dataclass
class QualityResult:
    stage: str
    dataset: str
    check: str
    passed: bool
    severity: Severity
    column: str | None = None
    metric: float | None = None
    threshold: str | None = None
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class QualityGateError(RuntimeError):
    def __init__(self, failures: list[QualityResult]):
        self.failures = failures
        names = ", ".join(f"{f.dataset}.{f.check}({f.column or '*'})" for f in failures)
        super().__init__(f"{len(failures)} blocking quality check(s) failed: {names}")


class QualityReport:
    def __init__(self) -> None:
        self.results: list[QualityResult] = []

    def add(self, result: QualityResult) -> QualityResult:
        self.results.append(result)
        return result

    def extend(self, results: list[QualityResult]) -> None:
        self.results.extend(results)

    @property
    def blocking_failures(self) -> list[QualityResult]:
        return [r for r in self.results if not r.passed and r.severity == "error"]

    def raise_on_errors(self) -> None:
        if self.blocking_failures:
            raise QualityGateError(self.blocking_failures)

    def to_dicts(self) -> list[dict]:
        return [r.to_dict() for r in self.results]


# ---------------------------------------------------------------- checks

def required_columns(df: pl.DataFrame, cols: list[str], *, stage: str, dataset: str) -> QualityResult:
    missing = [c for c in cols if c not in df.columns]
    return QualityResult(stage, dataset, "required_columns", not missing, "error",
                         metric=float(len(missing)), threshold="0 missing",
                         details={"missing": missing, "found": df.columns})


def min_rows(df: pl.DataFrame, n: int, *, stage: str, dataset: str) -> QualityResult:
    return QualityResult(stage, dataset, "min_rows", df.height >= n, "error",
                         metric=float(df.height), threshold=f">= {n}")


def null_share(df: pl.DataFrame, col: str, max_share: float, *, stage: str, dataset: str,
               severity: Severity = "error") -> QualityResult:
    share = df[col].null_count() / max(df.height, 1)
    return QualityResult(stage, dataset, "null_share", share <= max_share, severity, column=col,
                         metric=round(share, 6), threshold=f"<= {max_share}")


def unique(df: pl.DataFrame, cols: list[str], *, stage: str, dataset: str) -> QualityResult:
    dupes = df.height - df.unique(subset=cols).height
    return QualityResult(stage, dataset, "unique", dupes == 0, "error", column=",".join(cols),
                         metric=float(dupes), threshold="0 duplicates")


def share_matching(df: pl.DataFrame, col: str, expr: pl.Expr, min_share: float, *, check: str,
                   stage: str, dataset: str, severity: Severity = "error") -> QualityResult:
    """Share of rows for which ``expr`` (a boolean expression) is true."""
    ok = df.select(expr.fill_null(False).sum()).item()
    share = ok / max(df.height, 1)
    bad_examples = df.filter(~expr.fill_null(False))[col].head(5).to_list()
    return QualityResult(stage, dataset, check, share >= min_share, severity, column=col,
                         metric=round(share, 6), threshold=f">= {min_share}",
                         details={"examples_failing": [str(v)[:80] for v in bad_examples]})


def in_range(df: pl.DataFrame, col: str, lo: float, hi: float, *, stage: str, dataset: str,
             allow_null: bool = True) -> QualityResult:
    s = df[col]
    out = s.filter(s.is_not_null() & ((s < lo) | (s > hi))).len()
    nulls = 0 if allow_null else s.null_count()
    return QualityResult(stage, dataset, "in_range", out + nulls == 0, "error", column=col,
                         metric=float(out + nulls), threshold=f"[{lo}, {hi}]")


def metric(name: str, value: float, *, stage: str, dataset: str, column: str | None = None,
           details: dict | None = None) -> QualityResult:
    """Informational measurement (always passes) - recorded for monitoring trends."""
    return QualityResult(stage, dataset, name, True, "info", column=column, metric=float(value),
                         details=details or {})


def bounded(name: str, value: float, *, max_value: float | None = None, min_value: float | None = None,
            stage: str, dataset: str, severity: Severity = "warning", column: str | None = None,
            details: dict | None = None) -> QualityResult:
    ok = (max_value is None or value <= max_value) and (min_value is None or value >= min_value)
    bounds = " and ".join(b for b in (
        f">= {min_value}" if min_value is not None else "",
        f"<= {max_value}" if max_value is not None else "") if b)
    return QualityResult(stage, dataset, name, ok, severity, column=column, metric=float(value),
                         threshold=bounds, details=details or {})
