"""TF-IDF (word + character n-grams) + class-weighted logistic regression."""
from __future__ import annotations

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.pipeline import FeatureUnion, Pipeline

from ml.metrics import SENTIMENT_LABELS

C_GRID = (0.5, 1.0, 2.0, 4.0)


def make_pipeline(C: float) -> Pipeline:
    features = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, max_features=200_000,
                                 sublinear_tf=True, lowercase=True)),
        # character n-grams make the model robust to typos and give it some multilingual coverage
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=3, max_features=300_000,
                                 sublinear_tf=True, lowercase=True)),
    ])
    # scikit-learn >= 1.10 deprecates C in favour of alpha = 1/C (identical model)
    clf = LogisticRegression(alpha=1.0 / C, class_weight="balanced", max_iter=3000)
    return Pipeline([("features", features), ("clf", clf)])


def train_with_validation(x_train, y_train, x_val, y_val) -> tuple[Pipeline, dict]:
    search = {}
    best, best_f1, best_C = None, -1.0, None
    for C in C_GRID:
        model = make_pipeline(C).fit(x_train, y_train)
        f1 = f1_score(y_val, model.predict(x_val), average="macro")
        search[str(C)] = round(float(f1), 4)
        if f1 > best_f1:
            best, best_f1, best_C = model, f1, C
    return best, {"selection_metric": "val_macro_f1", "grid_C": search, "best_C": best_C}


def predict_proba(model: Pipeline, texts: list[str]) -> np.ndarray:
    """Probabilities in SENTIMENT_LABELS order."""
    proba = model.predict_proba(texts)
    order = [list(model.classes_).index(lab) for lab in SENTIMENT_LABELS]
    return proba[:, order]
