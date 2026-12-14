"""Text normalisation expressions shared by the cleaning stages."""
from __future__ import annotations

import csv
from pathlib import Path

import polars as pl

REPLACEMENT_CHAR = "�"
MAPPINGS_DIR = Path(__file__).parent / "mappings"

# Control characters (except tab/newline, which are collapsed anyway), zero-width chars and BOM.
_INVISIBLE = r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‍⁠﻿]"

# Repair rules for U+FFFD that the source introduced. Only patterns whose
# original character is unambiguous are repaired; everything else is left and flagged.
REPAIR_RULES: list[tuple[str, str, str]] = [
    # you�ll, We�re, world�s, don�t  ->  apostrophe
    ("apostrophe", r"([A-Za-z])\x{FFFD}(s|ll|re|ve|t|d|m)\b", "${1}'${2}"),
    # "Part 2 � China"  ->  en dash between spaced words
    ("spaced_dash", r" \x{FFFD} ", " – "),
]


def normalize(expr: pl.Expr) -> pl.Expr:
    """Unicode NFC, drop invisible characters, collapse whitespace, trim."""
    return (expr.str.normalize("NFC")
            .str.replace_all(_INVISIBLE, "")
            .str.replace_all(r"\s+", " ")
            .str.strip_chars())


def repair_replacement_chars(expr: pl.Expr) -> pl.Expr:
    for _name, pattern, repl in REPAIR_RULES:
        expr = expr.str.replace_all(pattern, repl)
    return expr


def count_replacement_chars(expr: pl.Expr) -> pl.Expr:
    return expr.str.count_matches(REPLACEMENT_CHAR, literal=True)


def load_mapping(filename: str, key: str, value: str) -> dict[str, str]:
    with (MAPPINGS_DIR / filename).open(encoding="utf-8", newline="") as f:
        return {row[key]: row[value] for row in csv.DictReader(f) if row.get(key)}
