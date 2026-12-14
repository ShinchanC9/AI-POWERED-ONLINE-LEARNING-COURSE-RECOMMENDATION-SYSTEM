# Raw Dataset Profile

Profiled 2026-12-15 with `scripts/profile_datasets.py` (schema-agnostic, all columns read as text, nothing executed).
The raw zips are treated as immutable inputs; profiling reads the CSVs directly from inside them.

## Inputs

| Zip | SHA-256 | Member | Bytes | Rows | Cols |
|---|---|---|---|---|---|
| `course dataset .zip` | `a134775c5e4f6c83bb9e05a6a7204a9e54dd4bc2208bcc759b6740946543eafe` | `Coursera.csv` | 5,280,109 | 3,522 | 7 |
| `reviews dataset.zip` | `ea72e215246b6858a98800a4f8cab309bc85056e03ac5723f987b0e54808a4a5` | `reviews.csv` | 16,763,599 | 107,018 | 3 |
| | | `reviews_by_course.csv` | 21,664,998 | 140,320 | 3 |

Total ≈ 44 MB uncompressed → single-machine processing (Polars) is appropriate; distributed processing (Spark) is not justified.

## Coursera.csv — course catalogue

Columns: `Course Name`, `University`, `Difficulty Level`, `Course Rating`, `Course URL`, `Course Description`, `Skills`. No nulls or blanks.

| Finding | Evidence | Planned handling |
|---|---|---|
| Exact duplicate rows | 98 | Drop; log count |
| Unique key | `Course URL` is unique after exact de-duplication (3,424 courses); all URLs are `coursera.org/learn/<slug>` | Use slug as natural key |
| Same name, different course | 8 names (e.g. "Corporate Strategy" by two universities) | Keep both; they have distinct URLs |
| Lost characters at source | 7,199 literal U+FFFD characters (e.g. `Universit�t M�nchen`); the file is valid UTF-8, the accents were destroyed before publication | Cannot be recovered from data; flag affected rows, remove U+FFFD from text used for vectorisation; university names repaired only via a documented, reviewable mapping |
| Non-numeric rating | 82 rows `Not Calibrated` | → NULL rating with `rating_status = not_calibrated` |
| Rating distribution | 1.0–5.0, mean 4.55, median 4.6 | Bayesian-adjusted score for ranking (no rating counts available in catalogue) |
| Difficulty | Beginner 1444, Advanced 1005, Intermediate 837, Conversant 186, Not Calibrated 50 | Keep original label; `Not Calibrated` → unknown |
| Skills format | Tokens separated by double spaces; 35,231 tokens, 8,553 distinct; mixes curated skills with noisy auto-tags (`lambda calculus` on a solar-cell course) and lower-case category slugs | Split on 2+ spaces, normalise case, separate category slugs; treat as weak signal alongside description |
| Description length | median 1,033 chars, max 8,977 | Primary text for content-based retrieval |

## reviews_by_course.csv — reviews with course id

Columns: `CourseId` (slug), `Review`, `Label` (1–5 stars).

| Finding | Evidence | Planned handling |
|---|---|---|
| Exact duplicate rows | 3,016 | Drop |
| Conflicting labels | 374 (course, text) pairs appear with different labels | Keep for aggregates; exclude from sentiment train/test |
| Label imbalance | 5★ 106,516 · 4★ 22,460 · 3★ 5,923 · 2★ 2,554 · 1★ 2,867 | Class weighting; report macro-F1 and per-class metrics, not accuracy alone |
| Repeated generic texts | "Great course!" ×509, "Excellent" ×401, … | De-duplicate texts **before** train/test split to prevent leakage |
| Very short reviews | 1,453 with ≤ 3 characters | Kept for star aggregates; excluded from theme extraction |
| Non-English text | 14,736 reviews contain non-ASCII characters (Spanish, Portuguese, etc.) | Language detection; decide model per measured share |
| Markup / formula-like text | 26 HTML-like, 54 start with `= + - @` | Rendered as plain text only; neutralised on any CSV export |
| Reviews per course | 1–8,570, median 20 | Show review statistics only with sample size; minimum-count threshold for comparisons |

## reviews.csv

`Id`, `Review`, `Label`. 107,018 rows, **no course id**. Every (text, label) pair also exists in `reviews_by_course.csv` (100 % overlap), so it adds no information.
Decision: keep in the raw layer for provenance; do **not** ingest as a second source (it would double-count reviews and leak between sentiment splits).

## Integration: catalogue ↔ reviews

| Metric | Value |
|---|---|
| Distinct `CourseId` in reviews | 1,835 |
| Catalogue slugs | 3,424 |
| Exact slug matches | 1,138 |
| Reviews attached to catalogue courses | 95,828 of 140,320 (68.3 %) |

Unmatched review ids look like courses absent from the catalogue (many Spanish-language courses, e.g. `administracion-estrategica`), not formatting differences. A fuzzy-matching pass will be measured, but no match will be accepted without a high similarity threshold and a logged review sample. Unmatched reviews remain usable for training the sentiment model.

## Consequences for the AI design

- **Collaborative filtering is not possible from this data.** Neither file contains any user or reviewer identifier, so there are no legitimate user–course interactions. It will not be simulated. The only interaction data will be what real app users generate (saves, views), which is documented as insufficient for evaluation at project scale.
- **Recommendation = content-based retrieval + quality signals** (rating, review sentiment, difficulty match, user profile).
- **Sentiment analysis has real labels** (star ratings) → supervised training with proper splits is feasible.
- **Recommender evaluation** cannot use interaction-based Precision@K. Options: known-item retrieval (MRR / Recall@K) and a small human-judged relevance set created and documented by the team.

## Licences (Kaggle metadata API, 2026-12-15)

| Dataset | Licence | Collected | Consequence |
|---|---|---|---|
| [Coursera Courses Dataset 2021](https://www.kaggle.com/datasets/khusheekapoor/coursera-courses-dataset-2021) — Khushee Kapoor | **Unknown** (author: "I do not own any information") | Sep 2021, scraped from public Coursera pages | Academic, non-commercial use with attribution; raw files are not redistributed |
| [100K Coursera's Course Reviews](https://www.kaggle.com/datasets/septa97/100k-courseras-course-reviews-dataset) — Jan Charles Maghirang Adona | **ODbL 1.0** (database) + **DbCL 1.0** (contents) | May 2017, scraped | Attribution required; a publicly used derived database must be offered under ODbL |

The 4-year gap between the two collections explains most unmatched reviews (courses retired before 2021).
Policy: raw and processed data are never committed to git or served as static files; the public app shows course
metadata, aggregates and short review excerpts with attribution. This is not legal advice — confirm with your institution if the app is made public.
