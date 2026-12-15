"""Evaluation metrics for classification and ranking."""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

SENTIMENT_LABELS = ["negative", "neutral", "positive"]


def classification_report(y_true: Sequence[str], y_pred: Sequence[str], labels=SENTIMENT_LABELS) -> dict:
    from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix,
                                 f1_score, precision_recall_fscore_support)

    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, average=None, zero_division=0)
    return {
        "n": len(y_true),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0)), 4),
        "weighted_f1": round(float(f1_score(y_true, y_pred, labels=labels, average="weighted", zero_division=0)), 4),
        "per_class": {lab: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                            "f1": round(float(f[i]), 4), "support": int(s[i])} for i, lab in enumerate(labels)},
        "confusion_matrix": {"labels": list(labels),
                             "rows_true_cols_pred": confusion_matrix(y_true, y_pred, labels=labels).tolist()},
    }


# ------------------------------------------------------------------ ranking (binary relevance)

def precision_at_k(ranked: Sequence, relevant: set, k: int) -> float:
    return sum(1 for x in ranked[:k] if x in relevant) / k


def recall_at_k(ranked: Sequence, relevant: set, k: int) -> float:
    return sum(1 for x in ranked[:k] if x in relevant) / len(relevant) if relevant else 0.0


def ndcg_at_k(ranked: Sequence, relevant: set | dict, k: int) -> float:
    """NDCG@k. ``relevant`` may be a set (binary) or a dict item -> graded gain."""
    gains = relevant if isinstance(relevant, dict) else {x: 1.0 for x in relevant}
    dcg = sum(gains.get(x, 0.0) / math.log2(i + 2) for i, x in enumerate(ranked[:k]))
    ideal = sorted(gains.values(), reverse=True)[:k]
    idcg = sum(g / math.log2(i + 2) for i, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def reciprocal_rank(ranked: Sequence, relevant: set) -> float:
    for i, x in enumerate(ranked):
        if x in relevant:
            return 1.0 / (i + 1)
    return 0.0


def catalog_coverage(rankings: Sequence[Sequence], catalog_size: int, k: int) -> float:
    seen = {x for r in rankings for x in r[:k]}
    return len(seen) / catalog_size if catalog_size else 0.0


def intra_list_diversity(ranked_vectors: np.ndarray) -> float:
    """Mean pairwise (1 - cosine) between L2-normalised item vectors of one list."""
    n = ranked_vectors.shape[0]
    if n < 2:
        return 0.0
    sims = ranked_vectors @ ranked_vectors.T
    iu = np.triu_indices(n, 1)
    return float(np.mean(1.0 - sims[iu]))
