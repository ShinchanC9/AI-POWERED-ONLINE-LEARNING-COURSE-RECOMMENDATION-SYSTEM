# Demo walkthrough

About 15 minutes. Part 1 shows the Big Data layer and part 2 the app. They run one after the other, never together: the cluster and the Qwen model do not both fit in the laptop's RAM.

## Before the presentation (10 minutes ahead)

```powershell
cd "D:\Big Data"
. .\scripts\env.ps1
.\scripts\db.ps1 start
.\scripts\bigdata.ps1 -Action start -Profile hive     # about 3 minutes; ends with the security audit
```

Make sure no Ollama model is loaded: `ollama ps` should list nothing.

The Hadoop web pages (NameNode, YARN) listen inside WSL on loopback only. Windows cannot reach them by design, so everything is shown from the command line. Open a WSL shell for part 1:

```powershell
wsl -d BigData -u hadoop
```

## Part 1: Big Data layer (about 8 minutes)

**1. The cluster is real and locked down.**

```bash
jps                                            # NameNode, DataNode, ResourceManager, NodeManager, ...
bash "/mnt/d/Big Data/bigdata/scripts/cluster.sh" audit   # every listener on loopback, firewall active
```

**2. The data in HDFS.**

```bash
hdfs dfs -ls -R /coursedb/raw /coursedb/bronze | awk '{print $5, $8}'
hdfs dfs -du -s -h /coursedb/*
```

Talking points:
- The raw CSVs are checked against the dataset manifests' SHA-256 checksums when uploaded.
- Files are immutable; a re-run reports `same` instead of overwriting.

**3. Hive catalogue and a HiveQL query on Tez.**

```bash
beeline -u jdbc:hive2://127.0.0.1:10000/default -n hadoop --silent=true -e "
SHOW DATABASES; SHOW TABLES IN coursedb;
SELECT domain, courses, reviews, avg_stars, label_agreement
FROM analytics.domain_sentiment ORDER BY reviews DESC LIMIT 5;"
```

**4. Spark on YARN rebuilds the curated data from the raw files.** This takes about 2 minutes, so start it, talk, then show the result:

```bash
bash "/mnt/d/Big Data/bigdata/scripts/curate.sh"
yarn application -list -appStates FINISHED | tail -5     # the Spark application ran on YARN
```

**5. Parity: Spark's output is identical to the original pipeline.** In PowerShell:

```powershell
python -m bigdata.check_parity artifacts/bigdata/curated/<the run id printed above>
```

Expected result: six `PASS` lines (courses 3,424, reviews 137,304, and so on). "Identical" means the same keys and columns, and every value equal.

**6. Analytics and controlled publishing.**

```bash
bash "/mnt/d/Big Data/bigdata/scripts/analytics.sh"     # HiveQL on Tez + 8 cross-checks
bash "/mnt/d/Big Data/bigdata/scripts/publish.sh"       # Spark JDBC → PostgreSQL staging
```

```powershell
python -m bigdata.publish artifacts/bigdata/publish/<run id>.json   # one transaction → analytics.*
```

Talking points:
- Spark's database role can write only to staging.
- The app's role can only read the published tables.
- A publish whose row count does not match staging is rolled back.

**7. Stop the cluster to free the RAM.**

```powershell
.\scripts\bigdata.ps1 -Action stop
```

## Part 2: the app (about 7 minutes)

```powershell
.\scripts\api.ps1                      # terminal 1
cd frontend; npm run dev               # terminal 2 → http://localhost:5173
```

1. **Recommend (`/recommend`):** type a learning goal in plain language.
   - Show the ranked list with its score breakdown: 70% retrieval relevance (MiniLM blended with TF-IDF), 15% shrunk rating, 10% review sentiment, 5% level match.
   - Qwen's explanations replace the standard reasons as they arrive. Mention the grounding check, which rejects numbers, names and promises not found in the course's facts.
2. **A course page (`/courses/<slug>`):**
   - review statistics: stars compared with model sentiment, and aspects;
   - the on-demand AI review summary, which quotes real reviews as evidence;
   - similar courses.
3. **Analytics (`/analytics`):** sentiment shares, star distribution, domains, levels, languages.
4. **Admin (`/admin`, admin account):** pipeline runs with their data-quality checks, models and metrics, user management, audit log.

## If something goes wrong

| Symptom | Fix |
|---|---|
| `bigdata.ps1 start` stops at HiveServer2 | It can take up to 3 minutes; run `.\scripts\bigdata.ps1 -Action status` |
| Spark job fails with a memory error | Check that Ollama has no model loaded (`ollama ps`) |
| App shows no data | `.\scripts\db.ps1 start`, then reload |
| Parity shows FAIL | Show `parity.json` in the run folder: it lists every mismatching key and value |
