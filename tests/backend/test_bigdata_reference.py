"""Reference export for Spark parity, against the pipeline-loaded test database."""
import polars as pl
import pytest
from sqlalchemy import create_engine

from bigdata.reference import POSTGRES_REFERENCES, export_postgres, published_run_id

pytestmark = pytest.mark.db


def test_exports_materialized_views_with_fixed_schema(loaded_db, tmp_path):
    engine = create_engine(loaded_db.test_database_url)          # application role: read-only use
    try:
        assert published_run_id(engine)
        paths = export_postgres(engine, tmp_path)
    finally:
        engine.dispose()

    assert set(paths) == set(POSTGRES_REFERENCES)
    stats = pl.read_parquet(paths["course_review_stats"])
    assert stats.schema == POSTGRES_REFERENCES["course_review_stats"][1]
    # Fixture reviews: python-basics has 5, 2 and 3 stars.
    row = stats.filter(pl.col("course_slug") == "python-basics").row(0, named=True)
    assert (row["n_reviews"], row["n_5"], row["n_3"], row["n_2"], row["avg_stars"]) == (3, 1, 1, 1, 3.333)
    assert stats["course_slug"].is_unique().all()
    assert pl.read_parquet(paths["course_sentiment"]).schema == POSTGRES_REFERENCES["course_sentiment"][1]
