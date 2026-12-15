#!/usr/bin/env bash
# Create the HDFS directory layout (idempotent). Runs as the hadoop user,
# who owns everything; with umask 027 nothing is world-readable except /tmp.
set -euo pipefail
source /etc/profile.d/bigdata.sh

mk() {  # path mode
  hdfs dfs -mkdir -p "$1"
  hdfs dfs -chmod "$2" "$1"
}

mk /coursedb      750   # project data (raw / clean / curated layers)
mk /warehouse     750   # Hive warehouse (external tables point into /coursedb)
mk /apps/tez      755   # Tez runtime archive
mk /apps/spark    755   # Spark jars archive
mk /spark-logs    1770  # Spark event logs (History Server)
mk /app-logs      1770  # YARN aggregated container logs
mk /tmp           1777  # MapReduce / Tez staging (sticky, as Hadoop expects)
mk /tmp/hive      1733  # Hive scratch dir
mk /user/hadoop   750

# Tez runtime: upload once, verify it matches the local copy.
if ! hdfs dfs -test -e /apps/tez/tez.tar.gz; then
  hdfs dfs -put /opt/tez/share/tez.tar.gz /apps/tez/tez.tar.gz
fi
local_size=$(stat -c %s /opt/tez/share/tez.tar.gz)
hdfs_size=$(hdfs dfs -stat %b /apps/tez/tez.tar.gz)
[[ $local_size == "$hdfs_size" ]] || { echo "tez.tar.gz size mismatch" >&2; exit 1; }

# Spark jars archive (spark.yarn.archive), so YARN containers do not re-upload ~300 MB
# of jars for every application. Stored uncompressed (zip -0): jars are already compressed.
if [[ -d /opt/spark/jars ]] && ! hdfs dfs -test -e /apps/spark/spark-jars.zip; then
  tmp=$(mktemp -d)
  (cd /opt/spark/jars && python3 -c 'import sys, zipfile, os
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_STORED) as z:
    for f in sorted(os.listdir(".")): z.write(f)' "$tmp/spark-jars.zip")
  hdfs dfs -put "$tmp/spark-jars.zip" /apps/spark/spark-jars.zip
  rm -rf "$tmp"
fi

hdfs dfs -ls / /apps
