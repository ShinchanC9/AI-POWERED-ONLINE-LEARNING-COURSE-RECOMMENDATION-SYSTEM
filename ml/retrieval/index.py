"""Course retrieval index used for both offline evaluation and online inference.

A document per course = title + skills + description (category slugs are not
part of the text, which keeps the category-based evaluation honest).
Scores: cosine similarity from TF-IDF, from sentence embeddings, or a blend.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import polars as pl
from sklearn.feature_extraction.text import TfidfVectorizer

EMBEDDING_MODELS = {
    "minilm": "sentence-transformers/all-MiniLM-L6-v2",
    "multilingual": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
}


def build_documents(courses: pl.DataFrame, skills: pl.DataFrame) -> pl.DataFrame:
    sk = (skills.sort("position").group_by("slug", maintain_order=True)
          .agg(skills=pl.col("skill")))
    return (courses.join(sk, on="slug", how="left")
            .with_columns(skills=pl.col("skills").fill_null([]))
            .with_columns(doc=pl.concat_str([
                pl.col("title"), pl.lit(". Skills: "), pl.col("skills").list.join(", "),
                pl.lit(". "), pl.col("description")]).str.replace_all("�", "", literal=True))
            .select("slug", "title", "skills", "doc"))


def _tfidf() -> TfidfVectorizer:
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_df=0.5, sublinear_tf=True,
                           stop_words="english", max_features=150_000, dtype=np.float32)


@dataclass
class CourseIndex:
    slugs: list[str]
    tfidf: TfidfVectorizer | None = None
    tfidf_matrix: object | None = None          # sparse, L2-normalised rows
    embedding_model_name: str | None = None
    embeddings: np.ndarray | None = None        # dense, L2-normalised rows
    alpha: float = 0.5                          # weight of embeddings in the blend
    _encoder: object | None = None

    # ------------------------------------------------------------ build
    @classmethod
    def build(cls, docs: pl.DataFrame, *, embedding: str | None = "minilm", alpha: float = 0.5,
              device: str | None = None, batch_size: int = 64) -> "CourseIndex":
        texts = docs["doc"].to_list()
        vec = _tfidf()
        mat = vec.fit_transform(texts)
        idx = cls(slugs=docs["slug"].to_list(), tfidf=vec, tfidf_matrix=mat, alpha=alpha)
        if embedding:
            idx.embedding_model_name = EMBEDDING_MODELS.get(embedding, embedding)
            enc = idx.encoder(device)
            idx.embeddings = enc.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                                        show_progress_bar=False, convert_to_numpy=True).astype(np.float32)
        return idx

    def encoder(self, device: str | None = None):
        if self._encoder is None:
            from sentence_transformers import SentenceTransformer
            self._encoder = SentenceTransformer(self.embedding_model_name, device=device)
        return self._encoder

    # ------------------------------------------------------------ scoring
    def tfidf_scores(self, query: str) -> np.ndarray:
        q = self.tfidf.transform([query])
        return np.asarray((self.tfidf_matrix @ q.T).todense()).ravel()

    def embedding_scores(self, query: str) -> np.ndarray:
        q = self.encoder().encode([query], normalize_embeddings=True, convert_to_numpy=True)[0]
        return self.embeddings @ q

    def scores(self, query: str, mode: str = "blend") -> np.ndarray:
        if mode == "tfidf" or self.embeddings is None:
            return self.tfidf_scores(query)
        if mode == "embedding":
            return self.embedding_scores(query)
        return self.alpha * self.embedding_scores(query) + (1 - self.alpha) * self.tfidf_scores(query)

    def item_similarity(self, mode: str = "blend") -> np.ndarray:
        """Full course x course similarity matrix (small catalogue: ~3.4k^2 floats)."""
        t = (self.tfidf_matrix @ self.tfidf_matrix.T).toarray().astype(np.float32)
        if mode == "tfidf" or self.embeddings is None:
            return t
        e = self.embeddings @ self.embeddings.T
        return e if mode == "embedding" else self.alpha * e + (1 - self.alpha) * t

    def item_scores(self, slug: str, mode: str = "blend") -> np.ndarray:
        """Similarity of one course to every course (one row of ``item_similarity``)."""
        i = self.slugs.index(slug)
        t = np.asarray((self.tfidf_matrix @ self.tfidf_matrix[i].T).todense()).ravel()
        if mode == "tfidf" or self.embeddings is None:
            return t
        e = self.embeddings @ self.embeddings[i]
        return e if mode == "embedding" else self.alpha * e + (1 - self.alpha) * t

    def search(self, query: str, k: int = 10, mode: str = "blend") -> list[tuple[str, float]]:
        s = self.scores(query, mode)
        top = np.argsort(-s)[:k]
        return [(self.slugs[i], float(s[i])) for i in top]

    def matched_terms(self, query: str, slug: str, n: int = 5) -> list[str]:
        """Query terms (uni/bi-grams) that also carry weight in the course document - for explanations."""
        q = self.tfidf.transform([query])
        row = self.tfidf_matrix[self.slugs.index(slug)]
        overlap = q.multiply(row)
        if overlap.nnz == 0:
            return []
        vocab = self.tfidf.get_feature_names_out()
        order = np.argsort(-overlap.data)[:n]
        return [str(vocab[overlap.indices[i]]) for i in order]

    # ------------------------------------------------------------ persistence
    def save(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        joblib.dump({"tfidf": self.tfidf, "tfidf_matrix": self.tfidf_matrix}, path / "tfidf.joblib", compress=3)
        if self.embeddings is not None:
            np.save(path / "embeddings.npy", self.embeddings)
        (path / "index.json").write_text(json.dumps({
            "slugs": self.slugs, "embedding_model": self.embedding_model_name, "alpha": self.alpha}),
            encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "CourseIndex":
        meta = json.loads((path / "index.json").read_text(encoding="utf-8"))
        t = joblib.load(path / "tfidf.joblib")
        emb = np.load(path / "embeddings.npy") if (path / "embeddings.npy").exists() else None
        return cls(slugs=meta["slugs"], tfidf=t["tfidf"], tfidf_matrix=t["tfidf_matrix"],
                   embedding_model_name=meta["embedding_model"], embeddings=emb, alpha=meta["alpha"])
