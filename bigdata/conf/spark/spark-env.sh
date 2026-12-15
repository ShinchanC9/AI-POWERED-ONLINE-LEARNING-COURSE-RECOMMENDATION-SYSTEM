#!/usr/bin/env bash
# Spark daemons (History Server) and drivers bind to loopback only.
export SPARK_LOCAL_IP=127.0.0.1
export SPARK_PUBLIC_DNS=localhost
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
export HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
# Driver-side Python: the same venv as the executors (numpy, pandas<3, pyarrow).
export PYSPARK_PYTHON=/opt/venv-bigdata/bin/python
export PYSPARK_DRIVER_PYTHON=/opt/venv-bigdata/bin/python
export SPARK_HISTORY_OPTS="-Dspark.history.ui.port=18080"
