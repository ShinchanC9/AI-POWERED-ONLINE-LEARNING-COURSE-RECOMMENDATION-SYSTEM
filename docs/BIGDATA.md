# Big Data layer (HDFS, YARN, Hive, Spark)

Status:

| Phase | State |
|---|---|
| P0 | Done |
| P1 | Done: HDFS, YARN, Hive 4.1.0 (Metastore, HiveServer2, Tez) and Spark 4.1.4 are installed, running and smoke-tested |
| P2 (HDFS and Hive data) | Done: raw files, bronze tables, reference outputs in HDFS, all registered in Hive and counted on Tez |
| P3 (Spark processing) | Done: Spark on YARN rebuilds the six curated datasets from the raw CSVs; row-level parity with the existing pipeline passes for all six |
| P5 (Hive analytics, Spark → PostgreSQL) | Done: five HiveQL reports on Tez, checked against the curated tables; Spark writes them to a PostgreSQL staging schema with its own restricted role; a checked, single-transaction publish makes them visible to the app |
| P8 (README, demo) | Done: root README, docs/DEMO.md walkthrough |

## Analytics and publishing (P5)

```
analytics.sh   HiveServer2 + Tez runs bigdata/hive/analytics.hql → analytics.* (external Parquet, /coursedb/analytics/<run>/)
publish.sh     Spark on YARN reads analytics.* → JDBC as spark_writer → PostgreSQL bigdata_staging.*
python -m bigdata.publish <manifest>   as course_owner, one transaction → PostgreSQL analytics.* (app reads, SELECT only)
```

| Report (Hive) | Rows | What it shows |
|---|---|---|
| `domain_sentiment` | 12 | Per domain: courses, reviews, average stars, star-derived vs model positive share, label agreement |
| `provider_summary` | 184 | Per provider: courses, rated courses, average rating, domains, reviews, average stars |
| `skill_summary` | 6,148 | Per skill: courses, domains, providers, average course rating, reviews |
| `domain_difficulty` | 54 | Domain × difficulty: courses and average rating |
| `review_length_by_star` | 5 | Per star rating: reviews, average and median length, short, English and label-conflict shares |

**In the app.** The Review analytics page (`/analytics`) ends with a "Big Data pipeline (Hadoop · Hive · Spark)" section fed by `GET /api/analytics/bigdata`. It shows the latest published run (run id, time, row counts per table), sentiment by subject (stars vs model), review length by star, top providers and skills, and subject by difficulty, all read from `analytics.*` with SELECT only. Before anything is published the endpoint answers `{"available": false}` and the page shows a short note.

**Checks** (`analytics.sh`, last run 2026-12-18, all PASS, Hive time 26 s): course totals equal 3,424, linked-review totals 94,666, skill count 6,148, skill links 34,251, all-review total 137,304, each computed independently from the `coursedb.*` tables.

**Who can do what in PostgreSQL** (tested 2026-12-18):

| Role | Can | Cannot (each tried, each denied) |
|---|---|---|
| `spark_writer` | Connect to `coursedb` (limit 5); create and replace tables in `bigdata_staging` | Read `courses` or `users`, read `analytics.*`, create tables in `analytics` or `public` |
| `course_owner` | Run `bigdata.publish`: check staged row counts, replace `analytics.*`, write `analytics.publish_log` | – |
| `course_app` (API) | Read `analytics.*` | Read `bigdata_staging.*`, delete from `analytics.*` |

- **Rollback, tested.** A manifest claiming one row more than was staged made `bigdata.publish` fail. The transaction rolled back, and both the publish log and the published tables were unchanged.
- **The `spark_writer` password** is 40 random characters in `~/.secrets/spark.jceks` inside WSL (`spark_pg_secret.sh`). Spark reads it through Hadoop's `Configuration.getPassword`, so it is never in argv, the environment or a file at runtime. PostgreSQL received only a SCRAM verifier (`bigdata/pg_spark_role.py`), and the plaintext was shredded.
- **Schema.** Migration `0006` creates `analytics` and `analytics.publish_log`; `bigdata_staging` is created by `pg_spark_role.py` (it needs a superuser to grant to a new role).

## Data in HDFS (P2): `bigdata/scripts/ingest.sh all`

| HDFS path | Hive table | What it is |
|---|---|---|
| `/coursedb/raw/<source>/<sha12>/` | – | The raw CSVs (manifest role "input" only) and their manifest; sha256 checked against the manifest |
| `/coursedb/bronze/<source>/<sha12>/` | `bronze.courses_2021`, `bronze.reviews_by_course` | Spark: raw CSV → Parquet, every column as text, header checked, `source_row` kept |
| `/coursedb/curated/<spark_run>/<dataset>/` | `coursedb.<dataset>` | Spark curated output (P3) |
| `/coursedb/reference/polars/<run>/`, `/coursedb/reference/postgres/<run>/` | `reference.polars_*`, `reference.pg_*` | Outputs of the existing pipeline, for parity |
| `/coursedb/models/sentiment/<artifact>/`, `/coursedb/models/themes/<artifact>/` | `reference.sentiment_review_predictions`, `reference.themes_course_aspects` | GPU model outputs from Windows |

- **Files are immutable.** An existing HDFS file is checked against its checksum, never overwritten; new files are uploaded under a temporary name and renamed only after the checksum matches. Re-running `ingest.sh` reports `same`.
- **Why Spark builds the bronze layer, not Hive.** `Coursera.csv` has 3 records with line breaks inside quoted fields. A line-based reader (Hive's CSV SerDe) would split them into extra rows; Spark's multi-line CSV parser reads 3,522 records, equal to Python's `csv` module.
- **One explicit Hive schema.** `course_aspects.parquet` stores two counts as unsigned 32-bit integers, which Hive's `LIKE FILE` inference rejects, so that table declares its columns. Hive's `SUM` of both columns equals pyarrow's (74,200 and 65,605).

Last run (2026-12-18), all PASS through HiveServer2 on Tez, with statistics disabled so every count scans the files:

| Table | COUNT(*) | Checked against |
|---|---|---|
| bronze.courses_2021 | 3,522 | Python `csv` record count |
| bronze.reviews_by_course | 140,320 | Python `csv` record count |
| reference.polars_courses / course_skills / categories / reviews | 3,424 / 34,251 / 56 / 137,304 | Parquet footers |
| reference.pg_course_review_stats / pg_course_sentiment | 1,152 / 1,152 | Parquet footers |
| reference.sentiment_review_predictions / themes_course_aspects | 137,304 / 2,909 | Parquet footers |

## Spark processing (P3): `bigdata/scripts/curate.sh`, then `python -m bigdata.check_parity`

`bigdata/jobs/curate.py` re-implements `pipeline/clean_courses.py`, `clean_reviews.py`, `integrate.py` and the two PostgreSQL aggregates with Spark DataFrames, reading the bronze tables:
- **Text:** Unicode NFC (pandas UDF), invisible characters removed, whitespace collapsed (Java regex with `(?U)`, matching Rust's Unicode `\s`), encoding repairs, provider name corrections.
- **Duplicates:** exact duplicates and duplicate slugs keep the first record, using the raw CSV row number, as Polars does.
- **Reviews:** filters, label conflicts, `review_key` (SHA-1 over the same fields), language detection with lingua 2.2.0 and the same settings, linking to courses by slug or approved alias.
- **Aggregates:** `course_review_stats` rounds as PostgreSQL rounds `numeric`, half away from zero, using exact integer arithmetic. `course_sentiment` joins the GPU predictions read from HDFS.

Output goes to `/coursedb/curated/<spark_run>/`, is registered as `coursedb.*`, and is copied to `artifacts/bigdata/curated/<spark_run>/` for the parity check.

Parity result, run `spark-20261218T062819Z` against pipeline run `20261214T225623Z-5f6f` (report in `parity.json` in that folder):

| Dataset | Rows (reference = Spark) | Columns compared | Result |
|---|---|---|---|
| courses | 3,424 | 11 | PASS |
| course_skills | 34,251 | 2 | PASS |
| categories | 56 | 1 | PASS |
| reviews | 137,304 | 11 | PASS |
| course_review_stats | 1,152 | 10 | PASS |
| course_sentiment | 1,152 | 5 | PASS |

"PASS" means:
- the same keys, with no missing, unexpected, duplicate or null keys;
- the same columns and type families;
- every value equal: text exactly, numbers within the dataset's tolerance (`bigdata/datasets.py`).

**The check catches small differences.** Changing one review's language, or adding 0.001 to one average, makes it fail.

**Not checked:** `course_aspects`, which is produced by the GPU themes step and not recomputed in Spark.

**Resources:** the job runs one single-core executor. lingua needs about 240 MB resident, but its native library maps more address space than Spark's Python limit allows, so the Python share is moved into `memoryOverhead` (container 1,536 MB, plus the 768 MB AM, inside the 2,560 MB YARN pool).

## Running the cluster

```powershell
.\scripts\bigdata.ps1 start -Profile hive   # HDFS + YARN + Hive Metastore + HiveServer2
.\scripts\bigdata.ps1 start           # HDFS + YARN only ("compute"); "-Profile storage" = HDFS only
.\scripts\bigdata.ps1 status          # daemons and memory
.\scripts\bigdata.ps1 audit           # every listener must be loopback (fails otherwise)
.\scripts\bigdata.ps1 smoke           # all live checks (see "Smoke tests")
.\scripts\bigdata.ps1 stop            # stop daemons and shut the distro down (memory back to Windows)
```

The API and frontend do not need the cluster. Stop it when it is not in use, and always before running Qwen.

**Measured on this laptop:**

| Measurement | compute profile | hive profile |
|---|---|---|
| Used inside WSL (7 GB limit) | 2.3 GB | 2.8 GB, after the smoke jobs |
| WSL VM working set seen by Windows | 3.5 GB | 5.9 GB, mostly Linux file cache; `stop` frees all of it |
| Cold start | 45 s | about 3 min (HiveServer2 is slowest) |

The distro disk (`.wsl\bigdata\ext4.vhdx`) is 8.15 GB. That includes the JDKs, Hadoop, Tez, Hive, Spark, the worker venv and about 1.5 GB of verified download archives in `/opt/dist`, kept for reinstalls.

YARN memory (2560 MB pool) is sized so that each kind of job fits:

| Job | Containers |
|---|---|
| Spark | AM 768 MB + one 2-core executor 1536 MB (768m heap, 384m overhead, 384m Python) |
| Tez | AM 1024 MB + tasks of 768 MB |

## WSL environment

| Item | Setting |
|---|---|
| Distro | `BigData`, Ubuntu 24.04.5 |
| Location | `D:\Big Data\.wsl\` (gitignored), swap file on D: |
| `C:\Users\loq\.wslconfig` | 7 GB memory, 6 CPUs, 4 GB swap, mirrored networking, Hyper-V firewall on, gradual memory reclaim, sparse disk |
| Users | Services run as the unprivileged `hadoop` user (password locked); root only for installs |
| Windows PATH | Not passed into Linux |
| Inbound connections | None. The Hyper-V firewall blocks inbound, which includes Windows itself |

Data moves in one direction only:
- WSL reads the project files under `/mnt/d` and puts them into HDFS.
- Spark connects *out* to PostgreSQL on Windows at `127.0.0.1:5433`.
- Windows never connects into WSL.

**Downloads.** Each one is verified before install: a checksum from the canonical Apache site, plus a GPG signature checked against the project's KEYS file (`bigdata/scripts/fetch_verify.sh`).

| Release | Checksum | Signed by |
|---|---|---|
| Hadoop 3.4.3 | SHA-512 | Steve Loughran |
| Tez 0.10.5 | SHA-512 | Laszlo Bodor |
| Hive 4.1.0 (archive.apache.org) | SHA-256 (the only one Hive publishes) | Butao Zhang (Hive release key) |
| Spark 4.1.4 | SHA-512 | Uros Bojanic |
| PostgreSQL JDBC 42.7.15 (Maven Central) | SHA-1 | pgjdbc release key, pinned by fingerprint (`fetch_jdbc.sh`) |

**Install.** `bigdata/scripts/install.sh` (run as root) unpacks these into `/opt/<name>-<version>` with `/opt/<name>` symlinks and installs every configuration file from `bigdata/conf`. The repository is the only source of configuration.

**PySpark workers** use `/opt/venv-bigdata`, pinned in `bigdata/requirements-spark.txt`. Spark 4.1 requires pandas below 3.0, so it is pinned to 2.3.3.

## Hive Metastore and credentials

- **Database.** The metastore uses PostgreSQL database `hive_metastore`, owned by role `hive_ms`.
  - The role has no superuser, create-database, create-role, replication or row-security-bypass rights, and at most 20 connections.
  - PUBLIC is revoked on `hive_metastore`. `coursedb` refuses `hive_ms` (tested).
  - `bigdata/metastore_db.py` creates and re-keys the role.
- **Password.** It is 40 random characters, generated inside WSL by `metastore_secret.sh`.
  - It is stored only in `/home/hadoop/.secrets/hive.jceks`, a Hadoop credential store (mode 600, in a 700 directory). `hive-site.xml` names the store, never the password.
  - PostgreSQL receives a SCRAM-SHA-256 verifier computed on the client, so the plaintext never reaches the server or its logs.
  - The temporary plaintext file was shredded after `schematool -initSchema`.
  - Limit: the keystore uses Hadoop's default store password, which only obfuscates. File permissions are the real protection.
  - To rotate: run `metastore_secret.sh create`, then `metastore_db.py`, then `metastore_secret.sh shred`.
- **Schema.** `schematool -info` reports metastore schema 4.1.0, matching the distribution.
- **Notification API.** The metastore's notification API stays authorization-checked (`metastore.event.db.notification.api.auth` on). HiveServer2 needs it, so the `hadoop` service user is a Hadoop proxy user, limited to loopback hosts and the `hadoop` group, rather than the check being switched off.
- **EOL mitigation.** Direct SQL is off (`hive.metastore.try.direct.sql`, and its `.ddl` variant, set to false), and a test pins it.

## Smoke tests (`.\scripts\bigdata.ps1 smoke`, last run 2026-12-15, all PASS)

| Check | Result |
|---|---|
| HDFS | `courses.parquet` (1.4 MB) put and read back byte-identical (SHA-256); replication 1 |
| YARN | A MapReduce job (pi estimator) finished on YARN |
| Hive on Tez | An external table over the real `courses.parquet` (schema taken from the file with `LIKE FILE PARQUET`). `COUNT(*)` ran as a Tez DAG on YARN and returned **3,424**, equal to the Parquet footer |
| Spark on YARN | Read that table *by name* through the metastore (client 4.1.0): 3,424 rows, 3,424 distinct `slug` values |

The test table and its HDFS files are removed afterwards.

## Network security, as tested

| Test | Result |
|---|---|
| Listener audit (hive profile) | All on loopback, one exception (below). Hive services bind `[::ffff:127.0.0.1]`, the IPv4 loopback on a dual-stack socket |
| Audit during a running Spark job | Driver RPC, block manager, executor ports and Spark UI (4040): all on loopback. YARN containers get `SPARK_LOCAL_IP=127.0.0.1` explicitly, because they do not read `spark-env.sh` |
| Windows → LAN IP 192.168.1.26, ports 9000, 9870, 8088, 9083, 10000, 10002, 13562 | Refused |
| Loopback inside WSL, ports 9000, 9870, 8088, 13562 | Works |

**The exception is YARN's ShuffleHandler (port 13562).** In Hadoop 3.4 it has no bind-address setting; its compiled configuration keys were inspected and none sets the address. It therefore listens on all interfaces. Three layers cover it:
1. **The Hyper-V firewall** blocks inbound traffic to WSL.
2. **An nftables guard inside the distro** (`bigdata/conf/nftables/bigdata.nft`, a boot service) drops every new inbound connection that does not arrive on loopback.

   In mirrored mode, WSL routes 127.0.0.1 traffic through `loopback0`, by way of the host's loopback. The guard accepts that interface only when *both* source and destination are 127.0.0.0/8.

   `tests/bigdata/test_conf.py` pins its exact accept rules.
3. **Every shuffle request must carry a per-job HMAC token.**

Not tested: an attempt from a second physical machine on the LAN.

**Authentication.** Hadoop runs with *simple* authentication: the client states its user name and the cluster believes it. This is not Kerberos. Security rests on nothing being reachable from the network, not on authentication.

## Architecture

```
Kaggle zips ─► existing Polars ingestion and checksums (Windows .venv), raw snapshot on D:
                 ▼
            HDFS /coursedb/raw/<source>/<sha12>/  (immutable, sha256-checked)
                 ▼
            Spark on YARN: bronze (raw CSV → Parquet)  → /coursedb/bronze/
                 ▼
            Spark 4.1.4 on YARN: cleaning, integration, aggregations → /coursedb/curated/<spark_run>/
                 │        (registered in the Hive Metastore 4.1, PostgreSQL database hive_metastore)
                 ▼
            HiveServer2 + Tez (HiveQL analytics)
                 ▼
            Spark JDBC → PostgreSQL staging → existing atomic publish → FastAPI → React
GPU models (XLM-R, MiniLM) stay on Windows. Their Parquet output is written to D:, and WSL puts it into HDFS.
```

This is a **single-node, pseudo-distributed development cluster**:
- **Real:** the HDFS protocol, YARN scheduling, the Hive catalogue and Tez execution, and Spark plans.
- **Not real:** fault tolerance and multi-node scaling.

## Versions

Chosen because every pairing is documented by the projects themselves (see the assessment in the project history).

| Component | Version | Java |
|---|---|---|
| Hadoop (HDFS, YARN) | 3.4.3 (installed) | 11 (OpenJDK 11) |
| Hive (Metastore, HiveServer2) | 4.1.0 (installed; EOL, see "Hive version decision") | 17 |
| Tez | 0.10.5 (installed, runtime archive in HDFS) | 17 (inside YARN containers) |
| Spark / PySpark | 4.1.4 (installed), Scala 2.13.17, Hive metastore client 4.1.0 | 17 |
| Ubuntu (WSL2) | 24.04 LTS, Python 3.12 | – |

## What exists now

| Path | Purpose | Tests |
|---|---|---|
| `bigdata/datasets.py` | The curated datasets Spark must produce: keys, tolerances, reference source | `tests/bigdata/test_parity.py` |
| `bigdata/parity.py` | Row-level parity check: keys, counts, duplicates, nulls, values within tolerance, schema. Run with `python -m bigdata.parity` | 11 unit tests |
| `bigdata/reference.py` | Reference export from the current implementation for the published run. Run with `python -m bigdata.reference` | `tests/backend/test_bigdata_reference.py` (test database) |
| `bigdata/conf/` | Hadoop, Hive, Tez, Spark and nftables configuration: loopback-only, ACLs and CSRF protection on, no secrets | `tests/bigdata/test_conf.py` |
| `bigdata/metastore_db.py` | Creates and re-keys the `hive_ms` role and `hive_metastore` database, with a client-side SCRAM verifier | `tests/bigdata/test_metastore_db.py`, plus a live login |
| `bigdata/scripts/` | See the list below | Run live against the cluster |
| `bigdata/jobs/smoke_hive_table.py` | Spark job: read a Hive table by name and aggregate it | `smoke.sh spark` |
| `bigdata/jobs/contracts.py` | Raw CSV column contracts for Spark (same headers as `pipeline/contracts.py`) | `tests/bigdata/test_jobs_contracts.py` |
| `bigdata/jobs/bronze.py` | Spark job: raw CSV → bronze Parquet table | `ingest.sh bronze` / `verify` |
| `bigdata/jobs/transforms.py` | Pipeline rules restated for Spark workers | `tests/bigdata/test_jobs_transforms.py` (identical on all real values) |
| `bigdata/jobs/curate.py` | Spark job: the six curated datasets | `bigdata/check_parity.py` |
| `bigdata/check_parity.py` | Parity of a Spark run against the references | Live run above |
| `bigdata/requirements-spark.txt` | Pinned PySpark worker packages | – |
| `scripts/bigdata.ps1` | Windows entry point: keep-alive, start and stop per profile, audit, smoke | Run live |

Scripts in `bigdata/scripts/`:
- `fetch_verify.sh` and `fetch_jdbc.sh`: download and verify the releases
- `install.sh`: install binaries and configuration
- `cluster.sh`: start, stop, status and the listener audit, with the storage, compute and hive profiles
- `hdfs_layout.sh`: create the HDFS folders and upload the Tez and Spark archives
- `metastore_secret.sh`: create, rotate and shred the metastore password
- `smoke.sh`: the live smoke tests
- `ingest.sh`: P2, files into HDFS, bronze tables, Hive tables and count verification
- `curate.sh`: P3, runs the Spark curation job and copies the output to D: for parity
- `analytics.sh`: P5, the HiveQL reports on Tez plus their checks
- `publish.sh`: P5, Spark JDBC copy of the reports into PostgreSQL staging
- `spark_pg_secret.sh`: create, rotate and shred the `spark_writer` password

### Parity references (run `20261214T225623Z-5f6f`)

Most course-level aggregation is not in Polars today. It lives in PostgreSQL materialized views and in `ml/themes.py`. The references therefore come from where each value is actually produced.

| Dataset | Rows | Reference source |
|---|---|---|
| courses | 3,424 | `data/processed/<run>/courses.parquet` (Polars) |
| course_skills | 34,251 | Polars |
| categories | 56 | Polars |
| reviews | 137,304 | Polars |
| course_review_stats | 1,152 | Materialized view, exported to `artifacts/bigdata/reference/<run>/` |
| course_sentiment | 1,152 | Materialized view, exported |
| course_aspects | 2,909 | `artifacts/themes/<active>/course_aspects.parquet` (Polars) |

## Decisions and known constraints

- **Cleaning runs in Spark too.** An earlier estimate said lingua needs about 1 GB per process. Measured in low-accuracy mode, it peaks at 238 MB, so Spark now does the full cleaning from the raw CSVs. The Polars pipeline stays as the reference and as the loader that works without the cluster.
- **Spark writes external tables.** It writes Parquet as Hive *external* tables with explicit `/warehouse` locations, avoiding Hive 4's managed-table (ACID) conversion, which Spark cannot write.
- **Aspect parity needs labels that aren't stored yet.** The sentence-level sentiment labels behind the aspect statistics are not persisted, so a GPU export step is needed before Spark can recompute them.
- **No collaborative filtering without real data.** ALS is not used unless genuine interaction data exists; no learner activity is generated.
- **Daemons are started with `setsid`.** When the `wsl.exe` session that launched a daemon ends, WSL sends it SIGHUP, which killed the NameNode in the first test. `cluster.sh` starts every daemon in its own session.
- **Local paths with spaces need a URI.** The Hadoop shell misreads local paths containing spaces ("Big Data"); scripts pass `file://` URIs with `%20`.

## Hive version decision

This was rechecked on 2026-12-15, before anything was downloaded.

**Spark side.** Spark 4.1.4, 4.2.1 and 4.3.0 all document Hive metastore clients only up to **4.1.0**.

**Hive side.**
- Hive's own lifecycle policy makes a release end-of-life once its successor ships, so **4.1.0 is EOL**. It is now only on archive.apache.org.
- **4.2.1** (24 Aug 2026) fixes three vulnerabilities:
  - metastore direct-SQL partition paths;
  - HiveServer2 SAML bearer tokens;
  - Avro SerDe schema URLs.
- 4.2.x needs JDK 21.

| Option | What it means |
|---|---|
| A: Hive 4.1.0 | Spark's documented version. We don't use SAML or Avro, and setting `hive.metastore.try.direct.sql=false` turns off the vulnerable direct-SQL path. Runs EOL software. |
| B: Hive 4.2.1 server, Spark's 4.1.0 metastore client | Has the fixes, but Spark doesn't document this pairing, so compatibility rests on our own tests. Adds JDK 21. |

**Chosen: option A** (owner's decision, 2026-12-15). Direct SQL is off, the SAML and Avro features are not used, and the metastore is reachable only from loopback. Revisit when a Spark release documents metastore 4.2.
