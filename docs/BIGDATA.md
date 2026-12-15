# Big Data layer (HDFS, YARN, Hive, Spark)

Status:

| Phase | State |
|---|---|
| P0 | Done |
| P1 | Done: HDFS, YARN, Hive 4.1.0 (Metastore, HiveServer2, Tez) and Spark 4.1.4 are installed, running and smoke-tested |
| P2 (HDFS and Hive data) | Next |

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
Kaggle zips ─► existing Polars ingestion, validation, cleaning (Windows .venv)
                 │  raw originals + clean Parquet
                 ▼
            HDFS /coursedb/raw/<source>/<sha256>/  (immutable)   /coursedb/clean/<run_id>/
                 ▼
            Hive Metastore 4.1 (PostgreSQL database hive_metastore) ── HiveServer2 + Tez (HiveQL analytics)
                 ▼
            Spark 4.1.3 on YARN: integration, course features, aggregations, MLlib  → /warehouse/curated.db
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
| `bigdata/requirements-spark.txt` | Pinned PySpark worker packages | – |
| `scripts/bigdata.ps1` | Windows entry point: keep-alive, start and stop per profile, audit, smoke | Run live |

Scripts in `bigdata/scripts/`:
- `fetch_verify.sh` and `fetch_jdbc.sh`: download and verify the releases
- `install.sh`: install binaries and configuration
- `cluster.sh`: start, stop, status and the listener audit, with the storage, compute and hive profiles
- `hdfs_layout.sh`: create the HDFS folders and upload the Tez and Spark archives
- `metastore_secret.sh`: create, rotate and shred the metastore password
- `smoke.sh`: the live smoke tests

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

- **Cleaning stays in Polars.** Language detection and text cleaning remain in the existing Polars stage; `lingua` needs about 1 GB per process, which does not fit a Spark Python worker on this laptop. Spark takes over from the clean layer.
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
