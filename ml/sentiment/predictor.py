"""Load any trained sentiment artifact behind one interface (inference only)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ml import artifacts
from ml.metrics import SENTIMENT_LABELS


class SentimentPredictor:
    def __init__(self, path: Path):
        self.path = path
        self.meta = artifacts.load_metadata(path)
        self.version = path.name
        self.approach = self.meta["approach"]
        self._model = self._tok = None
        if self.approach == "tfidf_logreg":
            import joblib
            self._model = joblib.load(path / "model.joblib")
        else:
            from ml.sentiment import transformer
            src = (path / "model") if self.approach == "fine_tuned_transformer" else \
                json.loads((path / "model_ref.json").read_text(encoding="utf-8"))["hf_model"]
            self._model, self._tok = transformer.load(src)

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        if self.approach == "tfidf_logreg":
            from ml.sentiment.baseline import predict_proba
            return predict_proba(self._model, texts)
        from ml.sentiment.transformer import predict_proba
        return predict_proba(self._model, self._tok, texts)

    def predict(self, texts: list[str]) -> list[str]:
        return [SENTIMENT_LABELS[i] for i in self.predict_proba(texts).argmax(1)]

    def close(self) -> None:
        if self._tok is not None:
            from ml.sentiment.transformer import free_gpu
            free_gpu(self._model)
        self._model = None


def load_active() -> SentimentPredictor:
    path = artifacts.active("sentiment")
    if path is None:
        raise FileNotFoundError("no active sentiment model; run `python -m ml.sentiment.train activate <version>`")
    return SentimentPredictor(path)
