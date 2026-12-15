"""Offline evaluation of course retrieval without user-interaction data.

The datasets contain no user ids, so interaction-based evaluation is impossible.
We use Coursera's own category assignment (domain/subdomain, extracted by the
pipeline and *not* included in the indexed text) as relevance labels:

* Task A - similar courses: for each course, rank all other courses; relevant =
  same subdomain. Measures whether "courses like this one" stay on topic.
* Task B - topic queries: the query is a subdomain name (e.g. "Machine Learning");
  relevant = courses in that subdomain. Proxy for free-text interest queries.

Caveat: subdomain names can appear literally in course text, which favours
lexical matching in Task B. Both tasks measure topical relevance only, not
whether a learner would enjoy the course.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from ml.clean_text import category_display
from ml.metrics import (catalog_coverage, intra_list_diversity, ndcg_at_k, precision_at_k,
                        reciprocal_rank, recall_at_k)

K = 10
MIN_GROUP = 5


def _groups(courses: pl.DataFrame) -> dict[str, set[int]]:
    rows = courses.with_row_index("i").filter(pl.col("subdomain").is_not_null())
    g = rows.group_by("subdomain").agg(pl.col("i")).filter(pl.col("i").list.len() >= MIN_GROUP)
    return {r["subdomain"]: set(r["i"]) for r in g.iter_rows(named=True)}


def _summary(per_query: dict[str, list[float]]) -> dict[str, float]:
    return {m: round(float(np.mean(v)), 4) for m, v in per_query.items()}


def similar_course_task(sim: np.ndarray, courses: pl.DataFrame, vectors: np.ndarray | None = None) -> dict:
    groups = _groups(courses)
    label = {i: sd for sd, members in groups.items() for i in members}
    domain = courses["domain"].to_list()
    m = {"p@10": [], "ndcg@10": [], "mrr": [], "domain_p@10": []}
    rankings, diversity = [], []
    for i, sd in label.items():
        s = sim[i].copy()
        s[i] = -np.inf
        ranked = np.argsort(-s)[:50].tolist()
        rel = groups[sd] - {i}
        m["p@10"].append(precision_at_k(ranked, rel, K))
        m["ndcg@10"].append(ndcg_at_k(ranked, rel, K))
        m["mrr"].append(reciprocal_rank(ranked, rel))
        m["domain_p@10"].append(sum(domain[j] == domain[i] for j in ranked[:K]) / K)
        rankings.append(ranked)
        if vectors is not None:
            diversity.append(intra_list_diversity(vectors[ranked[:K]]))
    out = _summary(m)
    out["queries"] = len(label)
    out["coverage@10"] = round(catalog_coverage(rankings, courses.height, K), 4)
    if diversity:
        out["intra_list_diversity@10"] = round(float(np.mean(diversity)), 4)
    return out


def topic_query_task(score_fn, courses: pl.DataFrame) -> dict:
    groups = _groups(courses)
    m = {"p@10": [], "recall@50": [], "ndcg@10": [], "mrr": []}
    for sd, rel in groups.items():
        s = score_fn(category_display(sd))
        ranked = np.argsort(-s)[:50].tolist()
        m["p@10"].append(precision_at_k(ranked, rel, K))
        m["recall@50"].append(recall_at_k(ranked, rel, 50))
        m["ndcg@10"].append(ndcg_at_k(ranked, rel, K))
        m["mrr"].append(reciprocal_rank(ranked, rel))
    out = _summary(m)
    out["queries"] = len(groups)
    return out


def baselines(courses: pl.DataFrame, seed: int = 7) -> dict:
    """Random ranking and 'highest rated first' (popularity proxy) on both tasks."""
    n = courses.height
    rng = np.random.default_rng(seed)
    rating = courses["rating"].fill_null(0).to_numpy()
    pop_order = np.lexsort((np.arange(n), -rating))
    sim_random = rng.random((n, n), dtype=np.float32)
    pop_sim = np.tile(-np.argsort(pop_order).astype(np.float32), (n, 1))  # same ranking for every query
    return {
        "random": {"similar_courses": similar_course_task(sim_random, courses),
                   "topic_queries": topic_query_task(lambda q: rng.random(n), courses)},
        "highest_rated": {"similar_courses": similar_course_task(pop_sim, courses),
                          "topic_queries": topic_query_task(lambda q: pop_sim[0], courses)},
    }
