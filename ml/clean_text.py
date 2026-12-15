"""Small text helpers shared by ML modules."""
from __future__ import annotations

from pipeline.clean_courses import category_name


def category_display(slug: str) -> str:
    """'machine-learning' -> 'Machine Learning' (used as a topic query)."""
    return category_name(slug)
