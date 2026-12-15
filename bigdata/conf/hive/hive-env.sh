#!/usr/bin/env bash
# Hive 4.1 requires JDK 17. hadoop-env.sh keeps this value (it only sets JAVA_HOME when unset).
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export HADOOP_HOME=/opt/hadoop
export HIVE_CONF_DIR=/opt/hive/conf
export TEZ_CONF_DIR=/opt/tez/conf
export HADOOP_CLASSPATH=/opt/tez/conf:/opt/tez/*:/opt/tez/lib/*:${HADOOP_CLASSPATH}

# Hive's log4j2 file (hive.log) goes with the other service logs, not /tmp.
export HADOOP_CLIENT_OPTS="${HADOOP_CLIENT_OPTS:-} -Dhive.log.dir=/data/hive/logs"

# Heap per service: HiveServer2 1 GB, Metastore 512 MB (overridden by the start script per service).
export HADOOP_HEAPSIZE=${HADOOP_HEAPSIZE:-1024}
