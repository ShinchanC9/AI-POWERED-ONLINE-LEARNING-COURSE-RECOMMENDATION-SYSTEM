"""Batch inference with the active models and publication to PostgreSQL.

    python -m ml.publish sentiment   # classify every review with the active sentiment model
    python -m ml.publish themes      # aspect mentions -> sentence sentiment -> per-course aspects
    python -m ml.publish retrieval   # register the active retrieval index (status for the admin dashboard)

Predictions are also written as Parquet next to the model artifact. Each publish
runs in one transaction and marks the model version active in ml_models.
"""
from __future__ import annotations

import argparse
import json
import logging

import polars as pl
import psycopg

from ml import artifacts, themes
from ml.data import load_processed
from ml.metrics import SENTIMENT_LABELS
from pipeline.settings import get_settings, psycopg_dsn

log = logging.getLogger("ml.publish")


def _conn():
    url = get_settings().owner_database_url
    if not url:
        raise RuntimeError("OWNER_DATABASE_URL is not configured")
    return psycopg.connect(psycopg_dsn(url))


def _register(cur, *, version, component, approach, data_run_id, path, metrics, params):
    cur.execute("UPDATE ml_models SET is_active = false WHERE component = %s AND is_active", (component,))
    cur.execute("""
        INSERT INTO ml_models (version, component, approach, data_run_id, artifact_path, metrics, params,
                               is_active, published_at)
        VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,true,now())
        ON CONFLICT (version) DO UPDATE SET metrics = EXCLUDED.metrics, params = EXCLUDED.params,
            is_active = true, published_at = now()""",
                (version, component, approach, data_run_id, str(path), json.dumps(metrics, default=str),
                 json.dumps(params, default=str)))


def publish_sentiment() -> str:
    from ml.sentiment.predictor import load_active

    pred = load_active()
    meta = pred.meta
    dv = load_processed(meta["data_version"])
    reviews = dv.tables["reviews"]
    log.info("classifying %d reviews with %s", reviews.height, pred.version)
    proba = pred.predict_proba(reviews["text"].to_list())
    pred.close()
    out = reviews.select("review_key").with_columns(
        label=pl.Series([SENTIMENT_LABELS[i] for i in proba.argmax(1)]),
        **{f"p_{lab}": pl.Series(proba[:, i].round(4)) for i, lab in enumerate(SENTIMENT_LABELS)})
    out.write_parquet(pred.path / "review_predictions.parquet")

    # agreement with the reviewers' own star-derived sentiment over *all* reviews (incl. training data)
    agree = float((out["label"] == reviews["star_sentiment"]).mean())
    with _conn() as conn, conn.transaction(), conn.cursor() as cur:
        _register(cur, version=pred.version, component="sentiment", approach=pred.approach,
                  data_run_id=dv.run_id, path=pred.path,
                  metrics={**meta["test_metrics"]["overall"], "agreement_with_star_labels_all_reviews": round(agree, 4)},
                  params=meta.get("params", {}))
        cur.execute("DELETE FROM review_sentiment WHERE model_version = %s", (pred.version,))
        cur.execute("CREATE TEMP TABLE stg (review_key char(40), label text, p_negative real, p_neutral real, "
                    "p_positive real) ON COMMIT DROP")
        with cur.copy("COPY stg FROM STDIN") as cp:
            for row in out.select("review_key", "label", "p_negative", "p_neutral", "p_positive").iter_rows():
                cp.write_row(row)
        cur.execute("INSERT INTO review_sentiment SELECT s.review_key, %s, s.label, s.p_negative, s.p_neutral, "
                    "s.p_positive FROM stg s JOIN reviews r USING (review_key)", (pred.version,))
        n = cur.rowcount
        cur.execute("REFRESH MATERIALIZED VIEW course_sentiment")
    log.info("published %d review predictions (agreement with star labels %.3f)", n, agree)
    return pred.version


def publish_themes() -> str:
    from ml.sentiment.predictor import load_active

    pred = load_active()
    dv = load_processed(pred.meta["data_version"])
    mentions = themes.aspect_mentions(dv.tables["reviews"])
    log.info("%d aspect mentions; classifying sentences", mentions.height)
    sentences = mentions["sentence"].unique().to_list()
    labels = dict(zip(sentences, pred.predict(sentences)))
    pred.close()
    mentions = mentions.with_columns(sentiment=pl.col("sentence").replace_strict(labels))
    per_course, overall = themes.aggregate(mentions)
    neg = mentions.filter(pl.col("sentiment") == "negative")["sentence"].unique().to_list()
    phrases = themes.distinctive_phrases(neg, sentences)

    version = artifacts.new_version(dv.run_id, "aspects-lexicon")
    out = artifacts.artifact_dir("themes", version)
    out.mkdir(parents=True)
    per_course.write_parquet(out / "course_aspects.parquet")
    metrics = {"aspect_mentions": mentions.height, "sentences_classified": len(sentences),
               "courses_with_aspects": per_course["course_slug"].n_unique(),
               "overall": overall.to_dicts(), "common_complaint_phrases": phrases}
    artifacts.save_metadata(out, component="themes", data_version=dv.run_id, sentiment_model=pred.version,
                            lexicon=themes.ASPECTS, min_mentions_per_course=5, metrics=metrics)
    artifacts.set_active("themes", version)

    with _conn() as conn, conn.transaction(), conn.cursor() as cur:
        _register(cur, version=version, component="themes", approach="aspect_lexicon+sentence_sentiment",
                  data_run_id=dv.run_id, path=out, metrics=metrics,
                  params={"sentiment_model": pred.version, "lexicon": themes.ASPECTS})
        cur.execute("CREATE TEMP TABLE stg (course_slug text, aspect text, mentions int, reviews int, "
                    "share_positive real, share_negative real) ON COMMIT DROP")
        with cur.copy("COPY stg FROM STDIN") as cp:
            for row in per_course.select("course_slug", "aspect", "mentions", "reviews", "share_positive",
                                         "share_negative").iter_rows():
                cp.write_row(row)
        cur.execute("INSERT INTO course_aspects SELECT c.id, %s, s.aspect, s.mentions, s.reviews, "
                    "s.share_positive, s.share_negative FROM stg s JOIN courses c ON c.slug = s.course_slug",
                    (version,))
    log.info("published themes %s: %d course-aspect rows", version, per_course.height)
    return version


def publish_retrieval() -> str:
    path = artifacts.active("retrieval")
    if path is None:
        raise FileNotFoundError("no active retrieval index; run `python -m ml.retrieval.build`")
    meta = artifacts.load_metadata(path)
    best = next(r for r in meta["results"] if r["config"] == meta["selected"])
    with _conn() as conn, conn.transaction(), conn.cursor() as cur:
        _register(cur, version=path.name, component="retrieval", approach=meta["selected"],
                  data_run_id=meta["data_version"], path=path,
                  metrics={"similar_courses": best["similar_courses"], "topic_queries": best["topic_queries"]},
                  params={"selection_metric": meta["selection_metric"]})
    return path.name


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["sentiment", "themes", "retrieval"])
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    fn = {"sentiment": publish_sentiment, "themes": publish_themes, "retrieval": publish_retrieval}[args.what]
    print(fn())


if __name__ == "__main__":
    main()
