#!/usr/bin/env bash
# P5: run the HiveQL analytics (bigdata/hive/analytics.hql) on Tez for the current Spark run,
# then check every result against totals computed independently from the curated tables.
# Runs as the hadoop user with the "hive" cluster profile up.
set -uo pipefail
source /etc/profile.d/bigdata.sh

ROOT="/mnt/d/Big Data"
HS2="jdbc:hive2://127.0.0.1:10000/default"
fail=0
pass() { echo "PASS $*"; }
bad()  { echo "FAIL $*"; fail=1; }
q() { beeline -u "$HS2" -n hadoop --silent=true --showHeader=false --outputformat=tsv2 \
        -e "SET hive.compute.query.using.stats=false; $1" 2>/dev/null | grep -v '^$' | tail -1; }

run=$(q "SHOW TBLPROPERTIES coursedb.reviews('run_id');" | awk '{print $NF}')
[[ $run == spark-* ]] || { echo "no Spark run registered on coursedb.reviews" >&2; exit 1; }
echo "Spark run: $run"

start=$(date +%s)
beeline -u "$HS2" -n hadoop --silent=true --hivevar run="$run" -f "$ROOT/bigdata/hive/analytics.hql" \
  >/dev/null 2>/tmp/analytics.err || { grep -E "Error|FAILED" /tmp/analytics.err | head -10; exit 1; }
echo "HiveQL analytics finished in $(( $(date +%s) - start )) s"

check() {  # label, query on the analytics table, query on the curated tables
  local got want; got=$(q "$2"); want=$(q "$3")
  [[ -n $got && $got == "$want" ]] && pass "$1: $got" || bad "$1: analytics $got, curated $want"
}
check "domain_sentiment courses"   "SELECT SUM(courses) FROM analytics.domain_sentiment;" "SELECT COUNT(*) FROM coursedb.courses;"
check "domain_sentiment reviews"   "SELECT SUM(reviews) FROM analytics.domain_sentiment;" "SELECT COUNT(*) FROM coursedb.reviews WHERE course_slug IS NOT NULL;"
check "provider_summary courses"   "SELECT SUM(courses) FROM analytics.provider_summary;" "SELECT COUNT(*) FROM coursedb.courses;"
check "provider_summary reviews"   "SELECT SUM(reviews) FROM analytics.provider_summary;" "SELECT COUNT(*) FROM coursedb.reviews WHERE course_slug IS NOT NULL;"
check "skill_summary skills"       "SELECT COUNT(*) FROM analytics.skill_summary;" "SELECT COUNT(DISTINCT skill_key) FROM coursedb.course_skills;"
check "skill_summary links"        "SELECT SUM(courses) FROM analytics.skill_summary;" "SELECT COUNT(*) FROM coursedb.course_skills;"
check "domain_difficulty courses"  "SELECT SUM(courses) FROM analytics.domain_difficulty;" "SELECT COUNT(*) FROM coursedb.courses;"
check "review_length_by_star rows" "SELECT SUM(reviews) FROM analytics.review_length_by_star;" "SELECT COUNT(*) FROM coursedb.reviews;"
exit $fail
