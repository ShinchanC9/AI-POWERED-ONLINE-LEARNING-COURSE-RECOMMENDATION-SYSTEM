#!/usr/bin/env bash
# P3: run the Spark curation job on YARN, then copy its output to D: for the parity check.
# Runs as the hadoop user inside WSL with the "hive" cluster profile up.
#
#   curate.sh            new Spark run spark-<UTC time>; prints its folder on D:
#
# Then, on Windows:  python -m bigdata.check_parity artifacts/bigdata/curated/<run_id>
set -euo pipefail
source /etc/profile.d/bigdata.sh

ROOT="/mnt/d/Big Data"
JOBS="$ROOT/bigdata/jobs"
PY=/opt/venv-bigdata/bin/python
strip() { tr -d '\r\n' < "$1"; }

ref_run=$(ls -1 "$ROOT/data/processed" | sort | tail -1)
model=$(strip "$ROOT/artifacts/sentiment/ACTIVE")
preds=/coursedb/models/sentiment/$model/review_predictions
hdfs dfs -test -d "$preds" || { echo "missing $preds (run ingest.sh reference)" >&2; exit 1; }
run_id="spark-$(date -u +%Y%m%dT%H%M%SZ)"

# One single-core executor. The Python worker loads lingua, whose native library embeds the
# language models: it needs ~240 MB resident but maps far more address space, so the
# pyspark.memory limit (an address-space rlimit) is switched off (0) and the Python share is
# given to memoryOverhead instead. Container 512 + 1024 = 1536 MB; with the 768 MB AM this
# fits the 2560 MB YARN pool, and YARN still enforces the container total.
out=$(spark-submit --name "curate-$run_id" \
        --conf spark.executor.cores=1 --conf spark.executor.memory=512m \
        --conf spark.executor.memoryOverhead=1024m --conf spark.executor.pyspark.memory=0 \
        --py-files "$JOBS/contracts.py,$JOBS/transforms.py" "$JOBS/curate.py" \
        "$run_id" "$ROOT/pipeline/mappings" "$preds" "$model" 2>/tmp/curate.err | tail -1)
[[ $out == \{* ]] || { echo "curate job failed:" >&2; grep -E "Error|Exception" /tmp/curate.err | head -20 >&2; exit 1; }
echo "$out"

dest="$ROOT/artifacts/bigdata/curated/$run_id"
mkdir -p "$dest"
hdfs dfs -get "/coursedb/curated/$run_id/*" "file://${dest// /%20}/"
find "$dest" -name '_SUCCESS' -o -name '.*.crc' | xargs -r rm -f
$PY -I -c 'import json,sys; d=json.loads(sys.argv[1]); d["reference_run_id"]=sys.argv[2]; d["sentiment_model"]=sys.argv[3]
open(sys.argv[4],"w",encoding="utf-8").write(json.dumps(d, indent=2))' "$out" "$ref_run" "$model" "$dest/run.json"
echo "copied to artifacts/bigdata/curated/$run_id"
