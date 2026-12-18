#!/usr/bin/env bash
# P2 ingestion: project files on D: -> HDFS /coursedb, registered in the Hive metastore.
# Runs as the hadoop user inside WSL; WSL reads /mnt/d, Windows never connects in.
#
#   ingest.sh raw        raw CSVs (manifest role "input" only), sha256-checked against the manifest
#   ingest.sh reference  current-implementation outputs Spark is compared with (P3):
#                        processed Parquet of the latest run, PostgreSQL view exports,
#                        and the GPU model outputs (sentiment predictions, aspect statistics)
#   ingest.sh bronze     Spark on YARN: raw CSV -> bronze Parquet tables (bronze.*)
#   ingest.sh hive       Hive external tables over the reference files (reference.*)
#   ingest.sh verify     row counts through HiveServer2 (Tez) against independent counts
#   ingest.sh all
#
# Every HDFS file is immutable: an existing file is checked, never overwritten. New files
# are written under a temporary name and renamed only after their checksum matches.
set -uo pipefail
source /etc/profile.d/bigdata.sh

ROOT="/mnt/d/Big Data"
PY=/opt/venv-bigdata/bin/python
JOBS="$ROOT/bigdata/jobs"
fail=0
pass() { echo "PASS $*"; }
bad()  { echo "FAIL $*"; fail=1; }
die()  { echo "FAIL $*" >&2; exit 1; }

# The Hadoop shell misparses local paths containing spaces; a file:// URI with %20 works.
local_uri() { local p=$1; echo "file://${p// /%20}"; }
sha_local() { sha256sum "$1" | cut -d' ' -f1; }
sha_hdfs()  { hdfs dfs -cat "$1" | sha256sum | cut -d' ' -f1; }
strip() { tr -d '\r\n' < "$1"; }

latest_run() { ls -1 "$ROOT/data/processed" | sort | tail -1; }

# put_verified <local file> <hdfs file> [expected sha256]
put_verified() {
  local src=$1 dst=$2 want=${3:-} have
  [[ -f $src ]] || { bad "missing local file $src"; return 1; }
  have=$(sha_local "$src")
  if [[ -n $want && $have != "$want" ]]; then bad "$src sha256 $have != manifest $want"; return 1; fi
  if hdfs dfs -test -e "$dst"; then
    [[ $(sha_hdfs "$dst") == "$have" ]] && { echo "same $dst"; return 0; }
    bad "$dst exists with different content (immutable; not overwritten)"; return 1
  fi
  hdfs dfs -mkdir -p "$(dirname "$dst")"
  hdfs dfs -put "$(local_uri "$src")" "$dst._COPYING" || { bad "put $dst"; return 1; }
  if [[ $(sha_hdfs "$dst._COPYING") != "$have" ]]; then
    hdfs dfs -rm -skipTrash "$dst._COPYING" >/dev/null; bad "$dst checksum after upload"; return 1
  fi
  hdfs dfs -mv "$dst._COPYING" "$dst" && echo "put  $dst (${have:0:12})"
}

# Members to ingest from a raw manifest: "name sha256" for role == input.
manifest_inputs() {
  $PY -I -c 'import json,sys
m=json.load(open(sys.argv[1], encoding="utf-8"))
for x in m["members"]:
    if x["role"] == "input": print(x["name"], x["sha256"])' "$1"
}

raw_dirs() { find "$ROOT/data/raw" -mindepth 2 -maxdepth 2 -type d | sort; }

ingest_raw() {
  local d src sha12 name sha
  for d in $(raw_dirs | sed 's/ /%SP%/g'); do
    d=${d//%SP%/ }; src=$(basename "$(dirname "$d")"); sha12=$(basename "$d")
    put_verified "$d/manifest.json" "/coursedb/raw/$src/$sha12/manifest.json" || continue
    while read -r name sha; do
      put_verified "$d/$name" "/coursedb/raw/$src/$sha12/$name" "$sha" \
        && pass "raw $src/$sha12/$name sha256 matches manifest"
    done < <(manifest_inputs "$d/manifest.json")
  done
}

active_artifact() { echo "$ROOT/artifacts/$1/$(strip "$ROOT/artifacts/$1/ACTIVE")"; }

ingest_reference() {
  local run t sent theme
  run=$(latest_run)
  for t in courses course_skills categories reviews; do
    put_verified "$ROOT/data/processed/$run/$t.parquet" "/coursedb/reference/polars/$run/$t/$t.parquet"
  done
  for t in course_review_stats course_sentiment; do
    put_verified "$ROOT/artifacts/bigdata/reference/$run/$t.parquet" "/coursedb/reference/postgres/$run/$t/$t.parquet"
  done
  # GPU model outputs: produced on Windows (CUDA), pushed into HDFS here.
  sent=$(active_artifact sentiment); theme=$(active_artifact themes)
  put_verified "$sent/review_predictions.parquet" \
    "/coursedb/models/sentiment/$(basename "$sent")/review_predictions/review_predictions.parquet"
  put_verified "$theme/course_aspects.parquet" \
    "/coursedb/models/themes/$(basename "$theme")/course_aspects/course_aspects.parquet"
  [[ $fail == 0 ]] && pass "reference files for run $run in HDFS"
}

# Independent record count of a CSV (Python csv module, handles quoted line breaks).
csv_records() { $PY -I -c 'import csv,sys
csv.field_size_limit(sys.maxsize)
with open(sys.argv[1], encoding="utf-8", newline="") as f: print(sum(1 for _ in csv.reader(f)) - 1)' "$1"; }

ingest_bronze() {
  local d src sha12 name sha out rows want
  for d in $(raw_dirs | sed 's/ /%SP%/g'); do
    d=${d//%SP%/ }; src=$(basename "$(dirname "$d")"); sha12=$(basename "$d")
    while read -r name sha; do
      out=$(spark-submit --name "bronze-$src" --py-files "$JOBS/contracts.py" "$JOBS/bronze.py" \
              "$src" "/coursedb/raw/$src/$sha12/$name" "/coursedb/bronze/$src/$sha12" 2>/dev/null | tail -1)
      rows=$($PY -I -c 'import json,sys; print(json.loads(sys.argv[1])["rows"])' "$out" 2>/dev/null)
      want=$(csv_records "$d/$name")
      [[ -n $rows && $rows == "$want" ]] && pass "bronze $src: $out" \
        || bad "bronze $src: expected $want records, got: ${out:-no output}"
    done < <(manifest_inputs "$d/manifest.json")
  done
}

HS2="jdbc:hive2://127.0.0.1:10000/default"
beeline_q() { beeline -u "$HS2" -n hadoop --silent=true --showHeader=false --outputformat=tsv2 "$@" 2>/dev/null; }

# reference.<table> -> HDFS file it is created from
reference_tables() {
  local run sent theme
  run=$(latest_run); sent=$(basename "$(active_artifact sentiment)"); theme=$(basename "$(active_artifact themes)")
  for t in courses course_skills categories reviews; do
    echo "polars_$t /coursedb/reference/polars/$run/$t/$t.parquet"
  done
  for t in course_review_stats course_sentiment; do
    echo "pg_$t /coursedb/reference/postgres/$run/$t/$t.parquet"
  done
  echo "sentiment_review_predictions /coursedb/models/sentiment/$sent/review_predictions/review_predictions.parquet"
  echo "themes_course_aspects /coursedb/models/themes/$theme/course_aspects/course_aspects.parquet"
}

ingest_hive() {
  local sql name file
  sql="CREATE DATABASE IF NOT EXISTS reference COMMENT 'Outputs of the pre-Spark implementation, for parity' LOCATION '/warehouse/reference.db';"
  while read -r name file; do
    # Re-pointing to a new run replaces the table definition only; data files are untouched.
    sql+=" DROP TABLE IF EXISTS reference.$name;"
    if [[ $name == themes_course_aspects ]]; then
      # Polars wrote the counts as unsigned 32-bit integers, which Hive's schema inference
      # rejects ("Failed to infer schema"); declared explicitly, Hive reads them as INT.
      sql+=" CREATE EXTERNAL TABLE reference.$name (course_slug STRING, aspect STRING, mentions INT,"
      sql+=" reviews INT, share_positive DOUBLE, share_negative DOUBLE)"
    else
      sql+=" CREATE EXTERNAL TABLE reference.$name LIKE FILE PARQUET 'hdfs://127.0.0.1:9000$file'"
    fi
    sql+=" STORED AS PARQUET LOCATION 'hdfs://127.0.0.1:9000$(dirname "$file")'"
    sql+=" TBLPROPERTIES ('source_file'='$file');"
  done < <(reference_tables)
  beeline -u "$HS2" -n hadoop --silent=true -e "$sql" >/dev/null 2>/tmp/ingest_hive.err \
    && pass "hive tables reference.* created" || { bad "hive DDL"; tail -20 /tmp/ingest_hive.err; }
}

footer_rows() { hdfs dfs -cat "$1" > /tmp/footer.$$ && $PY -I -c 'import sys, pyarrow.parquet as pq; print(pq.ParquetFile(sys.argv[1]).metadata.num_rows)' /tmp/footer.$$; rm -f /tmp/footer.$$; }

verify() {
  local name file want got d src sha12 nm sha
  local q="SET hive.compute.query.using.stats=false; SET hive.execution.engine=tez;"
  while read -r name file; do
    want=$(footer_rows "$file"); got=$(beeline_q -e "$q SELECT COUNT(*) FROM reference.$name;" | tail -1)
    [[ $got == "$want" ]] && pass "hive reference.$name COUNT(*) = $got (Parquet footer $want)" \
                          || bad "hive reference.$name COUNT(*) = ${got:-?}, footer $want"
  done < <(reference_tables)
  for d in $(raw_dirs | sed 's/ /%SP%/g'); do
    d=${d//%SP%/ }; src=$(basename "$(dirname "$d")")
    while read -r nm sha; do
      want=$(csv_records "$d/$nm")
      tbl=$($PY -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from contracts import RAW_SOURCES; print(RAW_SOURCES[sys.argv[2]]["table"])' "$JOBS" "$src")
      got=$(beeline_q -e "$q SELECT COUNT(*) FROM bronze.$tbl;" | tail -1)
      [[ $got == "$want" ]] && pass "hive bronze.$tbl COUNT(*) = $got (csv records $want)" \
                            || bad "hive bronze.$tbl COUNT(*) = ${got:-?}, csv records $want"
    done < <(manifest_inputs "$d/manifest.json")
  done
}

case ${1:-} in
  raw) ingest_raw ;;
  reference) ingest_reference ;;
  bronze) ingest_bronze ;;
  hive) ingest_hive ;;
  verify) verify ;;
  all) ingest_raw; ingest_reference; ingest_bronze; ingest_hive; verify ;;
  *) echo "usage: $0 raw|reference|bronze|hive|verify|all" >&2; exit 2 ;;
esac
exit $fail
