"""Build and evaluate course retrieval indexes, then save the selected one.

    python -m ml.retrieval.build

Configurations: TF-IDF, two sentence-embedding models, and TF-IDF/embedding blends.
Selection uses Task A (similar courses) NDCG@10; Task B is reported as a second,
independent check so the choice is not tuned to a single proxy.
"""
from __future__ import annotations

import argparse
import logging

import polars as pl

from ml import artifacts
from ml.data import load_processed
from ml.retrieval.evaluate import baselines, similar_course_task, topic_query_task
from ml.retrieval.index import EMBEDDING_MODELS, CourseIndex, build_documents

log = logging.getLogger("ml.retrieval")
COMPONENT = "retrieval"
ALPHAS = (0.25, 0.5, 0.75)


def run(device: str | None = None) -> str:
    dv = load_processed()
    courses = dv.tables["courses"]
    docs = build_documents(courses, dv.tables["course_skills"])
    assert docs["slug"].to_list() == courses["slug"].to_list()

    results, indexes = [], {}
    tfidf_only = CourseIndex.build(docs, embedding=None)
    results.append({"config": "tfidf", "embedding": None, "alpha": 0.0,
                    "similar_courses": similar_course_task(tfidf_only.item_similarity("tfidf"), courses),
                    "topic_queries": topic_query_task(lambda q: tfidf_only.scores(q, "tfidf"), courses)})
    log.info("tfidf done")

    for key in EMBEDDING_MODELS:
        idx = CourseIndex.build(docs, embedding=key, device=device)
        indexes[key] = idx
        emb_sim = idx.item_similarity("embedding")
        results.append({"config": f"embedding:{key}", "embedding": key, "alpha": 1.0,
                        "similar_courses": similar_course_task(emb_sim, courses, idx.embeddings),
                        "topic_queries": topic_query_task(lambda q: idx.scores(q, "embedding"), courses)})
        for a in ALPHAS:
            idx.alpha = a
            results.append({"config": f"blend:{key}:{a}", "embedding": key, "alpha": a,
                             "similar_courses": similar_course_task(idx.item_similarity("blend"), courses,
                                                                    idx.embeddings),
                             "topic_queries": topic_query_task(lambda q: idx.scores(q, "blend"), courses)})
        log.info("%s done", key)

    best = max(results, key=lambda r: r["similar_courses"]["ndcg@10"])
    chosen = indexes[best["embedding"]] if best["embedding"] else tfidf_only
    chosen.alpha = best["alpha"] if best["embedding"] else 0.0
    version = artifacts.new_version(dv.run_id, best["config"].replace(":", "-"))
    out = artifacts.artifact_dir(COMPONENT, version)
    chosen.save(out)
    artifacts.save_metadata(out, component=COMPONENT, data_version=dv.run_id, selected=best["config"],
                            selection_metric="similar_courses.ndcg@10", results=results,
                            baselines=baselines(courses), n_courses=courses.height)
    artifacts.set_active(COMPONENT, version)

    table = pl.DataFrame([{"config": r["config"],
                           "A_p@10": r["similar_courses"]["p@10"], "A_ndcg@10": r["similar_courses"]["ndcg@10"],
                           "A_mrr": r["similar_courses"]["mrr"], "A_cov@10": r["similar_courses"]["coverage@10"],
                           "B_p@10": r["topic_queries"]["p@10"], "B_ndcg@10": r["topic_queries"]["ndcg@10"],
                           "B_recall@50": r["topic_queries"]["recall@50"]} for r in results])
    with pl.Config(tbl_rows=30, tbl_cols=12, tbl_width_chars=160):
        print(table)
    print("selected:", best["config"], "->", version)
    return version


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default=None, help="cuda / cpu (default: auto)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(args.device)


if __name__ == "__main__":
    main()
