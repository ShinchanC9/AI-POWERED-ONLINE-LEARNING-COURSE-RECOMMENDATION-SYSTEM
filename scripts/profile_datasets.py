"""Schema-agnostic profiler for the raw Kaggle zips.

Reads every CSV inside each zip *as text only* (no type inference, nothing
executed), and reports structure and quality so the pipeline schema can be
designed from evidence rather than assumptions.

Usage:  python scripts/profile_datasets.py <zip> [<zip> ...]
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import polars as pl

MAX_UNCOMPRESSED = 500 * 1024 * 1024  # refuse suspiciously large members


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def profile_csv(name: str, raw: bytes) -> dict:
    text = raw.decode("utf-8", errors="replace")
    bad_utf8 = text.count("�")
    df = pl.read_csv(io.StringIO(text), infer_schema=False, truncate_ragged_lines=False)

    out: dict = {
        "file": name,
        "bytes": len(raw),
        "rows": df.height,
        "columns": df.width,
        "utf8_replacement_chars": bad_utf8,
        "exact_duplicate_rows": df.height - df.unique().height,
        "column_profiles": [],
    }
    for col in df.columns:
        s = df[col]
        stripped = s.str.strip_chars()
        non_null = s.drop_nulls()
        lengths = non_null.str.len_chars()
        numeric = stripped.str.replace_all(",", "").cast(pl.Float64, strict=False)
        n_numeric = numeric.drop_nulls().len()
        prof = {
            "name": col,
            "nulls": s.null_count(),
            "blank": int((stripped == "").sum() or 0),
            "distinct": s.n_unique(),
            "numeric_parseable": n_numeric,
            "len_min": int(lengths.min()) if len(lengths) else None,
            "len_median": float(lengths.median()) if len(lengths) else None,
            "len_max": int(lengths.max()) if len(lengths) else None,
            "examples": [v[:120] for v in non_null.head(3).to_list()],
        }
        if n_numeric and n_numeric >= 0.9 * max(len(non_null), 1):
            nums = numeric.drop_nulls()
            prof["numeric_stats"] = {
                "min": nums.min(), "max": nums.max(),
                "mean": round(nums.mean(), 4), "median": nums.median(),
            }
        if s.n_unique() <= 25:
            vc = s.value_counts(sort=True)
            prof["value_counts"] = {str(r[0]): r[1] for r in vc.iter_rows()}
        out["column_profiles"].append(prof)
    return out


def main(paths: list[str]) -> None:
    report = []
    for p in map(Path, paths):
        entry = {"zip": p.name, "zip_bytes": p.stat().st_size, "zip_sha256": sha256(p), "members": []}
        with zipfile.ZipFile(p) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if not info.filename.lower().endswith(".csv") or "/" in info.filename or ".." in info.filename:
                    entry["members"].append({"file": info.filename, "skipped": "not a top-level CSV"})
                    continue
                if info.file_size > MAX_UNCOMPRESSED:
                    entry["members"].append({"file": info.filename, "skipped": "too large"})
                    continue
                entry["members"].append(profile_csv(info.filename, zf.read(info)))
        report.append(entry)
    print(json.dumps(report, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
