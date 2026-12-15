"""Review themes: aspect mentions with sentence-level sentiment.

Aspects are detected with a transparent keyword lexicon (English reviews only);
each matching *sentence* is classified by the active sentiment model, so a review
that praises the instructor but criticises the grading contributes one positive
and one negative aspect mention. Lexicon matching is a documented heuristic
(no aspect-level ground truth exists in the data).
"""
from __future__ import annotations

import re

import polars as pl

ASPECTS: dict[str, str] = {
    "instructor": r"\b(instructor|instructors|teacher|teachers|professor|professors|prof|lecturer|lecturers|"
                  r"tutor|presenter|teaching style)\b",
    "explanations": r"\b(explain|explains|explained|explanation|explanations|clear|clearly|clarity|"
                    r"understandable|confusing|confused|unclear)\b",
    "content": r"\b(content|material|materials|topics|curriculum|syllabus|lectures|lecture|videos|video)\b",
    "assignments": r"\b(assignment|assignments|homework|exercise|exercises|quiz|quizzes|project|projects|"
                   r"peer review|peer reviews|peer-graded|grader|grading|graded|labs?|programming assignments?)\b",
    "pace_difficulty": r"\b(pace|too fast|too slow|difficult|difficulty|hard|easy|challenging|advanced|"
                       r"beginner|beginners|prerequisites?|level)\b",
    "practical_value": r"\b(practical|hands-on|hands on|real world|real-world|examples|applied|applicable|"
                       r"useful|job|jobs|career)\b",
    "platform_technical": r"\b(audio|sound|subtitles|captions|platform|bug|bugs|broken|technical issues?|"
                          r"error|errors|autograder|notebook|jupyter)\b",
    "certificate_cost": r"\b(certificate|certification|price|money|paid|pay to|for free|cost|expensive)\b",
    "workload": r"\b(workload|time consuming|time-consuming|hours|too long|lengthy|too much work)\b",
}
_COMPILED = {k: re.compile(v, re.IGNORECASE) for k, v in ASPECTS.items()}
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
MIN_CHARS = 15


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text) if len(s.strip()) >= 3]


def aspect_mentions(reviews: pl.DataFrame) -> pl.DataFrame:
    """One row per (review, aspect, sentence) for English reviews."""
    rows = []
    for key, slug, text in reviews.filter((pl.col("language") == "en") & (pl.col("char_len") >= MIN_CHARS)
                                          & pl.col("course_slug").is_not_null()) \
            .select("review_key", "course_slug", "text").iter_rows():
        for sent in split_sentences(text):
            for aspect, rx in _COMPILED.items():
                if rx.search(sent):
                    rows.append((key, slug, aspect, sent))
    return pl.DataFrame(rows, schema=["review_key", "course_slug", "aspect", "sentence"], orient="row")


def aggregate(mentions: pl.DataFrame, min_mentions: int = 5) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Per-course and global aspect statistics from mentions with a ``sentiment`` column."""
    def agg(df, by):
        return (df.group_by(by).agg(
            mentions=pl.len(),
            reviews=pl.col("review_key").n_unique(),
            share_positive=(pl.col("sentiment") == "positive").mean().round(4),
            share_negative=(pl.col("sentiment") == "negative").mean().round(4),
        ))
    per_course = agg(mentions, ["course_slug", "aspect"]).filter(pl.col("mentions") >= min_mentions) \
        .sort(["course_slug", "mentions"], descending=[False, True])
    overall = agg(mentions, ["aspect"]).sort("mentions", descending=True)
    return per_course, overall


def distinctive_phrases(texts_neg: list[str], texts_all: list[str], n: int = 25) -> list[tuple[str, float]]:
    """Bi/tri-grams over-represented in negative sentences vs all sentences (common complaints)."""
    from sklearn.feature_extraction.text import CountVectorizer
    import numpy as np

    vec = CountVectorizer(ngram_range=(2, 3), stop_words="english", min_df=5)
    vec.fit(texts_all)
    neg = np.asarray(vec.transform(texts_neg).sum(axis=0)).ravel() + 1
    allc = np.asarray(vec.transform(texts_all).sum(axis=0)).ravel() + 1
    ratio = np.log((neg / neg.sum()) / (allc / allc.sum()))
    score = ratio * np.log1p(neg)          # favour phrases that are both distinctive and frequent
    vocab = vec.get_feature_names_out()
    top = np.argsort(-score)[:n]
    return [(str(vocab[i]), round(float(score[i]), 3)) for i in top]
