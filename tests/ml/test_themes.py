import polars as pl

from ml.themes import aggregate, aspect_mentions, split_sentences


def _reviews(rows):
    return pl.DataFrame(rows, schema=["review_key", "course_slug", "text", "language", "char_len"], orient="row")


def test_split_sentences():
    assert split_sentences("Great instructor. The quizzes were broken!  Fine") == \
        ["Great instructor.", "The quizzes were broken!", "Fine"]
    assert split_sentences("Good. Ok") == ["Good."]       # fragments under 3 characters are dropped


def test_aspect_mentions_are_sentence_level_and_english_only():
    m = aspect_mentions(_reviews([
        ("k1", "py", "The professor explains everything well. But the quizzes had errors.", "en", 70),
        ("k2", "py", "El profesor es excelente y el material es muy bueno.", "es", 55),
        ("k3", None, "The instructor was great and very engaging overall.", "en", 50),  # unlinked course
        ("k4", "py", "ok", "en", 2),                                                   # too short
    ]))
    got = {(r["aspect"], r["sentence"]) for r in m.iter_rows(named=True)}
    assert ("instructor", "The professor explains everything well.") in got
    assert ("explanations", "The professor explains everything well.") in got
    assert ("assignments", "But the quizzes had errors.") in got
    assert ("platform_technical", "But the quizzes had errors.") in got
    assert set(m["review_key"]) == {"k1"}


def test_lexicon_ignores_common_false_positives():
    m = aspect_mentions(_reviews([("k", "py", "Great work, feel free to take it as long as you like.", "en", 60)]))
    assert m.height == 0


def test_aggregate_shares_and_minimum_mentions():
    rows = [("k%d" % i, "py", "instructor", "s", "positive" if i < 4 else "negative") for i in range(5)]
    rows += [("x", "ml", "instructor", "s", "positive")]
    mentions = pl.DataFrame(rows, schema=["review_key", "course_slug", "aspect", "sentence", "sentiment"],
                            orient="row")
    per_course, overall = aggregate(mentions, min_mentions=5)
    assert per_course.select("course_slug", "share_positive", "share_negative").row(0) == ("py", 0.8, 0.2)
    assert per_course.height == 1                       # 'ml' has only one mention
    assert overall.row(0, named=True)["mentions"] == 6
