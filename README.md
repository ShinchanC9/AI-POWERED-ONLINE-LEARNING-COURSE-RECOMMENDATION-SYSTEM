# AI-Powered Online Learning Course Recommendation System Using Big Data Management

Team: Rohan Ijantkar, Rohit Satav, Sneha Pol

A course recommendation system built on two public Kaggle datasets: 3,522 Coursera course records (2021) and 140,320 course reviews (2017). The data is processed on a Hadoop/Hive/Spark cluster and published to PostgreSQL. A FastAPI + React app serves search, recommendations and analytics, and a local Qwen model explains its recommendations.

Everything here works on real data only. There are no generated learners, clicks, enrolments or ratings. That is also why there is no collaborative filtering: the datasets contain no user–course interactions. See [docs/ML.md](docs/ML.md).

## Architecture

```
Kaggle archives ─► Python ingestion: content-addressed raw snapshot, checksums, data contracts
                        │
     ┌──────────────────┴───────────────────────────── Big Data layer (WSL2, Ubuntu on D:) ──┐
     │ HDFS   /coursedb/raw (immutable, sha256-checked) → /coursedb/bronze → /coursedb/curated│
     │ YARN   runs every job: Spark 4.1.4 (PySpark), Hive 4.1.0 on Tez 0.10.5, MapReduce    │
     │ Spark  cleaning, integration, aggregations; output identical to the reference pipeline│
     │ Hive   Metastore (in PostgreSQL) + HiveServer2: catalogue and HiveQL analytics on Tez  │
     │ Spark JDBC → PostgreSQL staging (restricted role) → checked, single-transaction publish│
     └────────────────────────────────────────────────────────────────────────────────────────┘
                        │
PostgreSQL 17 ─► FastAPI (auth, roles, catalogue, recommendations, analytics) ─► React app
       ▲                          │
GPU models on Windows:            └─► Qwen 3.5 4B via Ollama (grounded explanations, review summaries)
fine-tuned XLM-R sentiment, MiniLM retrieval
```

The app reads PostgreSQL only, so it runs with the cluster stopped. The cluster and Qwen are never run at the same time on the 16 GB laptop.

## Results

| Area | Result | Details |
|---|---|---|
| Data pipeline | 3,424 courses, 137,304 reviews; 94,666 reviews linked to 1,152 courses | [docs/PIPELINE.md](docs/PIPELINE.md) |
| Spark vs reference pipeline | All 6 curated datasets identical row by row (keys, columns, values) | [docs/BIGDATA.md](docs/BIGDATA.md) |
| Hive analytics | 5 HiveQL reports on Tez, each cross-checked against independent totals | [docs/BIGDATA.md](docs/BIGDATA.md) |
| Sentiment (fine-tuned XLM-R) | Macro-F1 0.699 on a held-out test set (TF-IDF baseline 0.608) | [docs/ML.md](docs/ML.md) |
| Retrieval (MiniLM blend) | NDCG@10 0.556 on 3,419 similar-course queries (random 0.036) | [docs/ML.md](docs/ML.md) |
| LLM explanations | Every explanation and summary is checked against the course's facts; ungrounded numbers, unknown names, links and unsupported promises are rejected | [docs/LLM.md](docs/LLM.md) |

## Running it

Everything lives under `D:\Big Data`. The Python, Node and PostgreSQL tools are portable copies inside the project.

**App (no cluster needed):**

```powershell
. .\scripts\env.ps1
.\scripts\db.ps1 start
.\scripts\api.ps1                       # API on http://127.0.0.1:8000
cd frontend; npm run dev                # app on http://localhost:5173
```

**Big Data layer (WSL distro "BigData"):**

```powershell
.\scripts\bigdata.ps1 -Action start -Profile hive     # HDFS, YARN, Metastore, HiveServer2 (about 3 min)
.\scripts\bigdata.ps1 -Action smoke                   # live smoke tests
wsl -d BigData -u hadoop -- bash "/mnt/d/Big Data/bigdata/scripts/ingest.sh" all      # data → HDFS + Hive
wsl -d BigData -u hadoop -- bash "/mnt/d/Big Data/bigdata/scripts/curate.sh"          # Spark curation
python -m bigdata.check_parity artifacts/bigdata/curated/<spark_run_id>               # parity
wsl -d BigData -u hadoop -- bash "/mnt/d/Big Data/bigdata/scripts/analytics.sh"       # HiveQL analytics
wsl -d BigData -u hadoop -- bash "/mnt/d/Big Data/bigdata/scripts/publish.sh"         # Spark → staging
python -m bigdata.publish artifacts/bigdata/publish/<spark_run_id>.json               # publish
.\scripts\bigdata.ps1 -Action stop
```

The full walkthrough for a presentation is in [docs/DEMO.md](docs/DEMO.md).

## Security

- App passwords are hashed with Argon2id. Database and service passwords live in git-ignored files or Hadoop credential stores; PostgreSQL receives only SCRAM verifiers for the Big Data roles.
- PostgreSQL roles are least-privilege:
  - the API role reads the catalogue, ML and analytics tables, and writes only app data (users, sessions, saved courses, audit log);
  - Spark's role can write only to a staging schema.
  Both boundaries are tested.
- Every Hadoop, Hive, Spark and PostgreSQL service listens on loopback only, and a firewall inside the WSL distro drops all other inbound traffic. Connections to the laptop's LAN address were refused on every service port when tested from Windows. A second machine was not tested.
- Hadoop uses simple authentication, not Kerberos. That is acceptable for a single-user development laptop and is documented as a limitation, not a production setup.
- Kaggle files are treated as untrusted input: read as text, validated, never executed.

## Documentation

| Document | Contents |
|---|---|
| [docs/DATA_PROFILE.md](docs/DATA_PROFILE.md) | Profiling of the raw datasets |
| [docs/PIPELINE.md](docs/PIPELINE.md) | Ingestion, cleaning, versioning, data quality |
| [docs/BIGDATA.md](docs/BIGDATA.md) | Cluster setup, HDFS/Hive data, Spark processing and parity, analytics and publishing, security |
| [docs/ML.md](docs/ML.md) | Sentiment models, retrieval, hybrid ranking, evaluation |
| [docs/LLM.md](docs/LLM.md) | Qwen integration, grounding checks, evaluation |
| [docs/BACKEND.md](docs/BACKEND.md) | API, authentication, roles, security controls |
| [docs/FRONTEND.md](docs/FRONTEND.md) | React app |
| [docs/DEMO.md](docs/DEMO.md) | Presentation walkthrough |

## Known limitations

- The cluster is single-node (pseudo-distributed). HDFS, YARN, Hive and Spark run for real, but there is no multi-node fault tolerance.
- Reviews (2017) predate the catalogue (2021): about 31% of reviews belong to courses that are no longer listed.
- Sentiment labels come from star ratings, not human annotation. Relevance is evaluated with category-based proxy tasks.
- Hive 4.1.0 is end-of-life. It was chosen because it is the newest Hive release Spark 4.1 documents as compatible; the mitigation is in [docs/BIGDATA.md](docs/BIGDATA.md).

## Data sources

- *Coursera Courses Dataset 2021* by Khushee Kapoor (Kaggle). Licence not stated by the author; used for academic, non-commercial work with attribution.
- *100K Coursera's Course Reviews Dataset* by Jan Charles Maghirang Adona (Kaggle), ODbL 1.0 / DbCL 1.0.

The raw files are not redistributed in this repository.
