"""Human relevance judgments for free-text learner queries.

    python -m ml.retrieval.judgments pool       # write eval/judgments.csv (empty 'relevance' column)
    python -m ml.retrieval.judgments evaluate   # metrics once the team has filled 'relevance'

Pooling: the top-10 of each system (TF-IDF, embeddings, hybrid ranking) are
merged per query, shuffled, and shown without system names, so annotators
cannot favour one system. Relevance scale: 0 = not relevant, 1 = partially,
2 = highly relevant. Judgments must be made by people (the project team) and
are never generated automatically.
"""
from __future__ import annotations

import argparse
import random

import polars as pl

from ml import artifacts
from ml.data import load_processed
from ml.metrics import ndcg_at_k, precision_at_k
from ml.retrieval.index import CourseIndex
from pipeline.settings import PROJECT_ROOT

EVAL_DIR = PROJECT_ROOT / "eval"
K = 10


def _systems(idx: CourseIndex):
    systems = {"tfidf": lambda q: idx.search(q, K, "tfidf")}
    if idx.embeddings is not None:
        systems["embedding"] = lambda q: idx.search(q, K, "embedding")
        systems["blend"] = lambda q: idx.search(q, K, "blend")
    return systems


def pool() -> None:
    idx = CourseIndex.load(artifacts.active("retrieval"))
    courses = load_processed().tables["courses"].select("slug", "title", "provider", "difficulty", "url")
    queries = pl.read_csv(EVAL_DIR / "queries.csv")
    rows = []
    rng = random.Random(42)
    for q in queries.iter_rows(named=True):
        pooled = {slug for fn in _systems(idx).values() for slug, _ in fn(q["query"])}
        for slug in rng.sample(sorted(pooled), len(pooled)):
            rows.append({"query_id": q["query_id"], "query": q["query"], "slug": slug})
    out = pl.DataFrame(rows).join(courses, on="slug", how="left").with_columns(
        relevance=pl.lit(None, pl.Int8), annotator=pl.lit(None, pl.String))
    path = EVAL_DIR / "judgments.csv"
    if path.exists():
        raise FileExistsError(f"{path} exists - refusing to overwrite judgments")
    out.write_csv(path)
    print(f"wrote {out.height} query-course pairs for annotation to {path}")


def evaluate() -> pl.DataFrame:
    j = pl.read_csv(EVAL_DIR / "judgments.csv")
    if j["relevance"].null_count():
        raise ValueError(f"{j['relevance'].null_count()} pairs are not yet judged")
    idx = CourseIndex.load(artifacts.active("retrieval"))
    queries = pl.read_csv(EVAL_DIR / "queries.csv")
    rows = []
    for name, fn in _systems(idx).items():
        p, n = [], []
        for q in queries.iter_rows(named=True):
            gains = {r["slug"]: float(r["relevance"]) for r in
                     j.filter(pl.col("query_id") == q["query_id"]).iter_rows(named=True)}
            ranked = [s for s, _ in fn(q["query"])]
            p.append(precision_at_k(ranked, {s for s, g in gains.items() if g >= 1}, K))
            n.append(ndcg_at_k(ranked, {s: g for s, g in gains.items() if g > 0}, K))
        rows.append({"system": name, "p@10": round(sum(p) / len(p), 4), "ndcg@10": round(sum(n) / len(n), 4)})
    return pl.DataFrame(rows)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pool", "evaluate"])
    args = ap.parse_args(argv)
    if args.cmd == "pool":
        pool()
    else:
        print(evaluate())


if __name__ == "__main__":
    main()
