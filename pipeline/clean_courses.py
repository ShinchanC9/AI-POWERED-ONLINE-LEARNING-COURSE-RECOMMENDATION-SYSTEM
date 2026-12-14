"""Clean the course catalogue (Coursera.csv).

Every transformation is counted in ``stats`` so that the run log documents
exactly what happened to the data (lineage).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import polars as pl

from . import quality as q
from .text import (count_replacement_chars, load_mapping, normalize,
                   repair_replacement_chars)

# Coursera's top-level domains, observed as the second-to-last token of the
# Skills field (see docs/DATA_PROFILE.md). The token after a domain is its subdomain.
DOMAINS = frozenset({
    "arts-and-humanities", "business", "computer-science", "data-science", "health",
    "information-technology", "language-learning", "life-sciences", "math-and-logic",
    "personal-development", "physical-science-and-engineering", "social-sciences",
})
_SLUG_TOKEN = re.compile(r"^[a-z]+(?:-[a-z]+)*$")
DIFFICULTY_RANK = {"Beginner": 1, "Intermediate": 2, "Advanced": 3}
_SMALL_WORDS = {"and", "of", "the", "for", "in"}


@dataclass
class ParsedSkills:
    skills: list[str]
    domain: str | None
    subdomain: str | None


def parse_skills(raw: str | None) -> ParsedSkills:
    """Split the Skills field into skills and the trailing domain/subdomain slugs.

    Format: skills separated by 2+ spaces; the final segment ends with
    ``<domain-slug> [<subdomain-slug>]`` separated by single spaces.
    """
    if not raw or not raw.strip():
        return ParsedSkills([], None, None)
    segments = [s.strip() for s in re.split(r"\s{2,}", raw.strip()) if s.strip()]
    tokens = segments[-1].split(" ")
    domain = subdomain = None
    if len(tokens) >= 2 and tokens[-2] in DOMAINS and _SLUG_TOKEN.match(tokens[-1]):
        domain, subdomain, rest = tokens[-2], tokens[-1], tokens[:-2]
    elif tokens[-1] in DOMAINS:
        domain, rest = tokens[-1], tokens[:-1]
    else:
        rest = tokens
    segments[-1] = " ".join(rest).strip()

    skills: list[str] = []
    seen: set[str] = set()
    for seg in segments:
        key = seg.casefold()
        if seg and key not in seen:
            seen.add(key)
            skills.append(seg)
    return ParsedSkills(skills, domain, subdomain)


def category_name(slug: str) -> str:
    words = slug.split("-")
    return " ".join(w if (i and w in _SMALL_WORDS) else w.capitalize() for i, w in enumerate(words))


@dataclass
class CleanCourses:
    courses: pl.DataFrame
    skills: pl.DataFrame
    stats: dict = field(default_factory=dict)
    quality: list[q.QualityResult] = field(default_factory=list)


def clean_courses(raw: pl.DataFrame) -> CleanCourses:
    stats: dict = {"rows_in": raw.height}
    uni_map = load_mapping("university_names.csv", "source_name", "corrected_name")

    df = raw.rename({
        "Course Name": "title", "University": "provider", "Difficulty Level": "difficulty_raw",
        "Course Rating": "rating_raw", "Course URL": "url", "Course Description": "description",
        "Skills": "skills_raw",
    }).select("title", "provider", "difficulty_raw", "rating_raw", "url", "description", "skills_raw")

    fffd_before = df.select(
        sum(count_replacement_chars(pl.col(c)).sum() for c in ("title", "provider", "description"))).item()

    # 1. Normalise text (skills keep their double-space separators until parsed)
    df = df.with_columns(
        *[normalize(pl.col(c)) for c in ("title", "provider", "difficulty_raw", "rating_raw", "url", "description")],
        pl.col("skills_raw").str.normalize("NFC").str.strip_chars(),
    )

    # 2. Exact duplicates
    before = df.height
    df = df.unique(maintain_order=True)
    stats["exact_duplicates_removed"] = before - df.height

    # 3. Natural key: slug from the canonical course URL
    df = df.with_columns(slug=pl.col("url").str.extract(r"/learn/([^/?#]+)"))
    stats["rows_without_slug"] = df["slug"].null_count()
    df = df.filter(pl.col("slug").is_not_null())
    df = df.with_columns(
        slug=pl.col("slug").str.to_lowercase(),
        url=pl.lit("https://www.coursera.org/learn/") + pl.col("slug").str.to_lowercase(),
    )
    before = df.height
    df = df.unique(subset=["slug"], keep="first", maintain_order=True)
    stats["duplicate_slugs_removed"] = before - df.height

    # 4. Rating: "Not Calibrated" -> NULL with an explicit status
    df = df.with_columns(rating=pl.col("rating_raw").cast(pl.Float64, strict=False).round(1))
    df = df.with_columns(rating_status=pl.when(pl.col("rating").is_not_null()).then(pl.lit("rated"))
                         .otherwise(pl.lit("not_calibrated")))
    stats["ratings_not_calibrated"] = df["rating"].null_count()

    # 5. Difficulty: keep the source label; rank only the ordered levels
    df = df.with_columns(
        difficulty=pl.when(pl.col("difficulty_raw") == "Not Calibrated").then(None)
        .otherwise(pl.col("difficulty_raw")),
        difficulty_rank=pl.col("difficulty_raw").replace_strict(DIFFICULTY_RANK, default=None,
                                                                return_dtype=pl.Int16),
    )

    # 6. Repair encoding damage: reviewed mapping for providers, safe rules for text
    stats["providers_repaired"] = df.filter(pl.col("provider").is_in(list(uni_map))).height
    df = df.with_columns(
        provider=pl.col("provider").replace(uni_map),
        title=repair_replacement_chars(pl.col("title")),
        description=repair_replacement_chars(pl.col("description")),
    )
    df = df.with_columns(
        encoding_loss_chars=(count_replacement_chars(pl.col("title"))
                             + count_replacement_chars(pl.col("provider"))
                             + count_replacement_chars(pl.col("description"))).cast(pl.Int32))
    fffd_after = int(df["encoding_loss_chars"].sum())
    stats["replacement_chars_before"] = int(fffd_before)
    stats["replacement_chars_after"] = fffd_after
    stats["rows_with_unrecoverable_chars"] = df.filter(pl.col("encoding_loss_chars") > 0).height

    # 7. Skills and categories
    parsed = [parse_skills(s) for s in df["skills_raw"].to_list()]
    df = df.with_columns(
        domain=pl.Series([p.domain for p in parsed], dtype=pl.String),
        subdomain=pl.Series([p.subdomain for p in parsed], dtype=pl.String),
    )
    skill_rows = [
        {"slug": slug, "skill": s.replace("�", "").strip(), "position": i}
        for slug, p in zip(df["slug"].to_list(), parsed)
        for i, s in enumerate(p.skills)
    ]
    skills = (pl.DataFrame(skill_rows, schema={"slug": pl.String, "skill": pl.String, "position": pl.Int32})
              .filter(pl.col("skill") != "")
              .with_columns(skill_key=pl.col("skill").str.to_lowercase())
              .unique(subset=["slug", "skill_key"], keep="first", maintain_order=True))
    stats["courses_without_category"] = df["domain"].null_count()
    stats["skill_links"] = skills.height
    stats["distinct_skills"] = skills["skill_key"].n_unique()

    courses = df.select("slug", "title", "provider", "difficulty", "difficulty_rank", "rating",
                        "rating_status", "url", "description", "domain", "subdomain", "encoding_loss_chars")
    stats["rows_out"] = courses.height

    s, d = "clean", "courses"
    checks = [
        q.unique(courses, ["slug"], stage=s, dataset=d),
        q.null_share(courses, "title", 0.0, stage=s, dataset=d),
        q.null_share(courses, "description", 0.0, stage=s, dataset=d),
        q.in_range(courses, "rating", 1.0, 5.0, stage=s, dataset=d),
        q.bounded("unrecoverable_char_rows_share", stats["rows_with_unrecoverable_chars"] / max(courses.height, 1),
                  max_value=0.10, stage=s, dataset=d),
        q.bounded("uncategorised_share", stats["courses_without_category"] / max(courses.height, 1),
                  max_value=0.20, stage=s, dataset=d, column="domain"),
        q.metric("replacement_chars_repaired", fffd_before - fffd_after, stage=s, dataset=d),
        q.metric("exact_duplicates_removed", stats["exact_duplicates_removed"], stage=s, dataset=d),
    ]
    return CleanCourses(courses, skills, stats, checks)
