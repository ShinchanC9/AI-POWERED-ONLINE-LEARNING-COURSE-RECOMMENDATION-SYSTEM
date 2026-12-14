"""Offline language identification for review text (lingua; no network calls)."""
from __future__ import annotations

from functools import lru_cache

MIN_CHARS = 15  # shorter texts ("Excelente", "good") are too ambiguous to label


@lru_cache(maxsize=1)
def _detector():
    from lingua import LanguageDetectorBuilder

    return (LanguageDetectorBuilder.from_all_languages()
            .with_low_accuracy_mode()
            .with_minimum_relative_distance(0.1)
            .build())


def detect_languages(texts: list[str]) -> list[str]:
    """ISO 639-1 code per text, or 'und' (undetermined) for short/uncertain text."""
    out = ["und"] * len(texts)
    idx = [i for i, t in enumerate(texts) if t and len(t) >= MIN_CHARS]
    if not idx:
        return out
    results = _detector().detect_languages_in_parallel_of([texts[i] for i in idx])
    for i, lang in zip(idx, results):
        if lang is not None:
            out[i] = lang.iso_code_639_1.name.lower()
    return out
