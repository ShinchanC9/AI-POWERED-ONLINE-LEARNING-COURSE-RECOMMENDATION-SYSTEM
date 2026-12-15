#!/usr/bin/env bash
# Smoke tests for the running cluster. Each prints PASS/FAIL; exits non-zero
# if any fails. Uses a real project file, never generated data.
#
#   smoke.sh hdfs   # write + read back + byte-for-byte compare
#   smoke.sh yarn   # a MapReduce job submitted to YARN (pi estimator)
#   smoke.sh hive   # external table over real Parquet, COUNT(*) on Tez, checked against the footer
#   smoke.sh spark  # Spark on YARN reads that Hive table by name through the metastore
set -uo pipefail
source /etc/profile.d/bigdata.sh

ROOT="/mnt/d/Big Data"
fail=0
pass() { echo "PASS $*"; }
bad()  { echo "FAIL $*"; fail=1; }

latest_run() { ls -1 "$ROOT/data/processed" | sort | tail -1; }
# The Hadoop shell misparses local paths containing spaces ("Big Data");
# an explicit file:// URI with %20 works.
local_uri() { local p=$1; echo "file://${p// /%20}"; }

smoke_hdfs() {
  local run src dst tmp
  run=$(latest_run); src="$ROOT/data/processed/$run/courses.parquet"
  [[ -f $src ]] || { bad "hdfs: no source file $src"; return; }
  dst=/tmp/smoke-$$/courses.parquet; tmp=$(mktemp -d)
  hdfs dfs -mkdir -p "$(dirname "$dst")" && hdfs dfs -put -f "$(local_uri "$src")" "$dst" || { bad "hdfs put"; return; }
  hdfs dfs -get "$dst" "$tmp/back.parquet" || { bad "hdfs get"; return; }
  local a b
  a=$(sha256sum "$src" | cut -d' ' -f1); b=$(sha256sum "$tmp/back.parquet" | cut -d' ' -f1)
  [[ $a == "$b" ]] && pass "hdfs round trip: $(stat -c %s "$src") bytes, sha256 ${a:0:16}... ($run)" \
                   || bad "hdfs round trip sha256 differs"
  local rep; rep=$(hdfs dfs -stat %r "$dst"); [[ $rep == 1 ]] && pass "hdfs replication = 1 (single node)" || bad "replication $rep"
  hdfs dfs -rm -r -skipTrash "/tmp/smoke-$$" >/dev/null; rm -rf "$tmp"
}

smoke_yarn() {
  local jar out
  jar=$(ls /opt/hadoop/share/hadoop/mapreduce/hadoop-mapreduce-examples-*.jar)
  out=$(HADOOP_ROOT_LOGGER=INFO,console yarn jar "$jar" pi 2 1000 2>&1)
  if grep -q "Estimated value of Pi is 3.14" <<<"$out"; then
    local app; app=$(grep -oE 'application_[0-9]+_[0-9]+' <<<"$out" | head -1)
    [[ -n $app ]] || { bad "yarn: no application id in client output"; return; }
    pass "yarn MapReduce job $app finished: $(grep -o 'Estimated value of Pi is [0-9.]*' <<<"$out")"
  else
    bad "yarn job"; tail -20 <<<"$out"
  fi
}

BEELINE_URL="jdbc:hive2://127.0.0.1:10000/default"
SMOKE_DIR=/tmp/smoke-catalog
SMOKE_TABLE=smoke.courses

beeline_q() { beeline -u "$BEELINE_URL" -n hadoop --silent=true --showHeader=false --outputformat=tsv2 -e "$1" 2>/dev/null; }

footer_rows() { /opt/venv-bigdata/bin/python -I -c 'import sys, pyarrow.parquet as pq; print(pq.ParquetFile(sys.argv[1]).metadata.num_rows)' "$1"; }

smoke_hive() {
  local run src expected got
  run=$(latest_run); src="$ROOT/data/processed/$run/courses.parquet"
  expected=$(footer_rows "$src")
  hdfs dfs -rm -r -f -skipTrash "$SMOKE_DIR" >/dev/null 2>&1 || true
  hdfs dfs -mkdir -p "$SMOKE_DIR/courses" && hdfs dfs -put -f "$(local_uri "$src")" "$SMOKE_DIR/courses/" \
    || { bad "hive: staging"; return; }
  beeline_q "CREATE DATABASE IF NOT EXISTS smoke LOCATION 'hdfs://localhost:9000$SMOKE_DIR/db';
             DROP TABLE IF EXISTS $SMOKE_TABLE;
             CREATE EXTERNAL TABLE $SMOKE_TABLE LIKE FILE PARQUET 'hdfs://localhost:9000$SMOKE_DIR/courses/courses.parquet'
               STORED AS PARQUET LOCATION 'hdfs://localhost:9000$SMOKE_DIR/courses';" >/dev/null \
    || { bad "hive: DDL"; return; }
  # SET forces a real Tez DAG on YARN (no answer from metastore statistics).
  got=$(beeline_q "SET hive.compute.query.using.stats=false; SET hive.execution.engine=tez;
                   SELECT COUNT(*) FROM $SMOKE_TABLE;" | tail -1 | tr -d '[:space:]')
  if [[ $got == "$expected" ]]; then
    local app; app=$(yarn application -list -appStates FINISHED,RUNNING 2>/dev/null | grep -i tez | awk '{print $1}' | sort | tail -1)
    pass "hive on tez: COUNT(*) = $got, equals Parquet footer ($run); YARN app ${app:-?}"
  else
    bad "hive on tez: COUNT(*) = '$got', expected $expected"
  fi
}

smoke_spark() {
  local out expected
  expected=$(footer_rows "$(ls "$ROOT/data/processed/$(latest_run)/courses.parquet")")
  out=$(spark-submit --name smoke-hive-table "$ROOT/bigdata/jobs/smoke_hive_table.py" "$SMOKE_TABLE" 2>/dev/null | tail -1)
  local rows; rows=$(/opt/venv-bigdata/bin/python -I -c 'import json,sys; print(json.loads(sys.argv[1])["rows"])' "$out" 2>/dev/null)
  if [[ $rows == "$expected" ]]; then
    pass "spark on yarn read $SMOKE_TABLE by name: $out"
  else
    bad "spark: expected $expected rows, got: ${out:-no output}"
  fi
}

smoke_cleanup() {
  beeline_q "DROP TABLE IF EXISTS $SMOKE_TABLE; DROP DATABASE IF EXISTS smoke;" >/dev/null
  hdfs dfs -rm -r -f -skipTrash "$SMOKE_DIR" >/dev/null 2>&1 || true
}

case ${1:-all} in
  hdfs) smoke_hdfs ;;
  yarn) smoke_yarn ;;
  hive) smoke_hive ;;
  spark) smoke_spark ;;
  catalog) smoke_hive; smoke_spark; smoke_cleanup ;;
  all)  smoke_hdfs; smoke_yarn
        # The catalog checks need the "hive" profile (HiveServer2 on 10000).
        if ss -ltnH "sport = :10000" | grep -q .; then smoke_hive; smoke_spark; smoke_cleanup
        else echo "SKIP hive/spark (start the cluster with the hive profile)"; fi ;;
  *) echo "usage: $0 hdfs|yarn|hive|spark|catalog|all" >&2; exit 2 ;;
esac
exit $fail
