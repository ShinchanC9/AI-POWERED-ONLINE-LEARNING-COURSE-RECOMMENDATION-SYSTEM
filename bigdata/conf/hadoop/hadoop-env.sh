#!/usr/bin/env bash
# Hadoop daemons run on JDK 11 (the newest Java that Hadoop 3.4.x supports at runtime).
# ":-" keeps a JAVA_HOME set by a caller: Hive and Spark launch through the hadoop scripts on JDK 17.
export JAVA_HOME=${JAVA_HOME:-/usr/lib/jvm/java-11-openjdk-amd64}
export HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
export HADOOP_LOG_DIR=/data/hadoop/logs
export HADOOP_PID_DIR=/data/hadoop/run

# Daemon heaps sized for a 16 GB laptop (measured in P1).
export HDFS_NAMENODE_OPTS="-Xms256m -Xmx512m"
export HDFS_DATANODE_OPTS="-Xms128m -Xmx256m"
export HDFS_SECONDARYNAMENODE_OPTS="-Xmx256m"
export YARN_RESOURCEMANAGER_OPTS="-Xms256m -Xmx512m"
export YARN_NODEMANAGER_OPTS="-Xms128m -Xmx256m"

# Daemons log to rotating files (log4j RollingFileAppender); client commands
# (hdfs dfs, yarn jar, ...) print warnings only, to the console.
export HADOOP_DAEMON_ROOT_LOGGER=INFO,RFA
export HADOOP_ROOT_LOGGER=${HADOOP_ROOT_LOGGER:-WARN,console}
