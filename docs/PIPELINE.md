# Data Pipeline

Batch ETL that turns the two Kaggle archives into a validated, versioned, query-ready PostgreSQL catalogue.

```
python -m pipeline.run                     # full run (load into PostgreSQL)
python -m pipeline.run --no-load           # stop after the processed Parquet layer
```

## Stages

| # | Stage | What it does | Output |
|---|---|---|---|
| 1 | `raw_snapshot` | Copies each archive into a content-addressed folder; checks member names, type (CSV only), size and compression ratio; extracts only expected files; writes checksums; makes files read-only | `data/raw/<source>/<sha12>/` |
| 2 | `validate_raw` | Reads CSVs strictly (UTF-8, all text, ragged rows rejected) and applies the raw contracts | quality results |
| 3 | `clean_courses` | Normalises text, removes duplicates, extracts slug key, parses ratings/difficulty, repairs encoding damage, parses skills and categories | — |
| 4 | `clean_reviews` | Normalises text, removes invalid rows and duplicates, flags label conflicts / short / markup, stable `review_key`, language detection | — |
| 5 | `write_clean` | Per-source cleaned tables | `data/clean/<run_id>/*.parquet` |
| 6 | `integrate` | Links reviews to courses (exact slug or approved alias), builds category hierarchy, exports fuzzy candidates for human review | — |
| 7 | `write_processed` | Load-ready tables + `slug_match_candidates.csv` | `data/processed/<run_id>/` |
| 8 | `load` | Atomic publish into PostgreSQL (single transaction) | database |

Every layer folder has a `manifest.json` (inputs, row counts, SHA-256 of each file, code version, transformations). Folders are written to a staging name and renamed only when complete, and are never modified afterwards. Reading a processed layer re-verifies its checksums.

## Data management mechanisms

| Concept | Implementation |
|---|---|
| Provenance | `dataset_sources` (URL, licence, collection date) and `dataset_versions` (archive SHA-256, members) |
| Dataset versioning | Raw: content-addressed by checksum. Clean/processed: one immutable folder per run id. Database: `first_seen_run` / `last_seen_run` on every course and review |
| Processing logs | `logs/pipeline/<run_id>.jsonl` and `pipeline_runs` + `pipeline_stage_runs` (status, duration, rows in/out/rejected) |
| Data quality monitoring | `data_quality_results`: every check with metric, threshold, severity. `error` failures stop the run before publishing; `warning`s are recorded |
| Integrity | Primary/foreign keys, CHECK constraints (rating range, slug/URL format, rating ↔ status consistency), post-load row-count verification inside the publishing transaction |
| Atomic publishing | One transaction: staging tables via COPY → upserts → deactivate removed courses → refresh materialised view. A failure or cancel leaves the previous version untouched (verified: a cancelled load left 0 partial rows) |
| Stable identities | Courses upserted by slug (ids survive reloads, so user data stays valid); reviews keyed by content hash |
| Efficient querying | Generated `tsvector` + GIN index for full-text search, trigram index on titles, indexes on category/difficulty/rating, `course_review_stats` materialised view |
| Least privilege | Pipeline/migrations use `course_owner`; the API role `course_app` has SELECT only on catalogue and pipeline tables (tested) |

## Results of the first full run (`20261214T225623Z-5f6f`, 46 s)

| Stage | In | Out | Removed |
|---|---|---|---|
| clean_courses | 3,522 | 3,424 | 98 exact duplicates |
| clean_reviews | 140,320 | 137,304 | 3,016 exact duplicates |
| integrate | 137,304 reviews | 94,666 linked (68.9 %) to 1,152 courses | — |
| load | — | 3,424 courses · 137,304 reviews · 34,251 course–skill links · 6,148 skills · 11 domains | — |

- Encoding repair: 7,190 → 3,399 replacement characters (apostrophes/dashes repaired, 96 provider names corrected). 805 courses (23.5 %) still contain unrecoverable characters → **warning** recorded; text is kept and flagged in `encoding_loss_chars`.
- Reviews: 758 rows with conflicting labels (0.55 %), 1,339 very short, 26 with markup.
- Language: en 97,801 · undetermined 16,444 · es 10,911 · pt 2,697 · fr 2,392 · zh 1,741 · ru 1,451 · others.
- 28 fuzzy course-id candidates were exported; inspection shows many are different courses (`machine-learning` → `pca-machine-learning`, `principles-of-computing-2` → `-1`), confirming that automatic fuzzy matching would corrupt the data. None applied.

## Known limitations

- Reviews (May 2017) predate the catalogue (Sep 2021); ~31 % of reviews belong to courses not in the catalogue. They stay in the database (unlinked) and remain usable for sentiment training.
- Language detection is unreliable for short or informal text; small counts for `la`, `nb`, `nn`, `tl` are likely misclassifications of short English reviews. Analyses that need English should use texts ≥ 15 characters and treat the label as an estimate.
- Skills are scraped auto-tags and include noise; they are a weak signal for recommendation.
- Courses have one category (the source gives one domain/subdomain pair).

## Adding a slug alias

Edit `pipeline/mappings/course_slug_aliases.csv` (`review_course_id,catalog_slug,approved_by,note`) after checking both course pages, then rerun. Aliases pointing to unknown slugs are ignored and counted.
