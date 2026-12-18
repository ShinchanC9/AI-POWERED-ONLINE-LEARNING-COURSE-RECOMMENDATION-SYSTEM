#!/usr/bin/env bash
# P5: Spark copies the Hive analytics tables to PostgreSQL staging (as spark_writer), and the
# result is saved to D: for the controlled publish on Windows:
#   python -m bigdata.publish artifacts/bigdata/publish/<spark_run_id>.json
set -euo pipefail
source /etc/profile.d/bigdata.sh

ROOT="/mnt/d/Big Data"
STORE="jceks://file$HOME/.secrets/spark.jceks"
TABLES=(domain_sentiment provider_summary skill_summary domain_difficulty review_length_by_star)

out=$(spark-submit --name publish-pg "$ROOT/bigdata/jobs/publish_pg.py" "$STORE" "${TABLES[@]}" \
        2>/tmp/publish.err | tail -1)
[[ $out == \{* ]] || { echo "publish job failed:" >&2; grep -E "Error|Exception" /tmp/publish.err | head -10 >&2; exit 1; }
echo "$out"
run=$(/opt/venv-bigdata/bin/python -I -c 'import json,sys; print(json.loads(sys.argv[1])["spark_run_id"])' "$out")
mkdir -p "$ROOT/artifacts/bigdata/publish"
printf '%s\n' "$out" > "$ROOT/artifacts/bigdata/publish/$run.json"
echo "staged; manifest artifacts/bigdata/publish/$run.json"
