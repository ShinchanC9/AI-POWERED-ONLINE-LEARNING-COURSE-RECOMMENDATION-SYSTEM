#!/usr/bin/env bash
# Install (or refresh) the Big Data stack inside the BigData distro from the verified
# downloads in /opt/dist (see fetch_verify.sh). Run as root; idempotent.
#
#   install.sh [hadoop|tez|hive|spark|conf|all]      (default all)
#
# Binaries go to /opt/<name>-<version> with a stable /opt/<name> symlink; configuration
# comes from bigdata/conf in the repository, so the repo is the single source of truth.
set -euo pipefail

REPO="/mnt/d/Big Data"
CONF="$REPO/bigdata/conf"
DIST=/opt/dist
HADOOP_V=3.4.3
TEZ_V=0.10.5
HIVE_V=4.1.0
SPARK_V=4.1.4
JDBC_V=42.7.15

unpack() {  # tarball target_dir link
  local tarball=$1 dir=$2 link=$3
  [[ -f $tarball ]] || { echo "missing $tarball (run fetch_verify.sh first)" >&2; exit 1; }
  if [[ ! -d $dir ]]; then
    mkdir -p "$dir"; tar -xzf "$tarball" -C "$dir" --strip-components=1
  fi
  ln -sfn "$(basename "$dir")" "/opt/$link"
  chown -R hadoop:hadoop "$dir"
  echo "  $link -> $dir ($(du -sh "$dir" | cut -f1))"
}

install_hadoop() { unpack $DIST/hadoop-$HADOOP_V.tar.gz /opt/hadoop-$HADOOP_V hadoop; }
install_tez()    { unpack $DIST/apache-tez-$TEZ_V-bin.tar.gz /opt/tez-$TEZ_V tez; mkdir -p /opt/tez/conf; }

install_hive() {
  unpack $DIST/apache-hive-$HIVE_V-bin.tar.gz /opt/hive-$HIVE_V hive
  install -o hadoop -g hadoop -m 644 $DIST/postgresql-$JDBC_V.jar /opt/hive/lib/
}

install_spark() {
  unpack $DIST/spark-$SPARK_V-bin-hadoop3.tgz /opt/spark-$SPARK_V spark
  install -o hadoop -g hadoop -m 644 $DIST/postgresql-$JDBC_V.jar /opt/spark/jars/
}

install_conf() {
  install -m 644 "$CONF"/hadoop/*.xml /opt/hadoop/etc/hadoop/
  install -m 755 "$CONF"/hadoop/hadoop-env.sh /opt/hadoop/etc/hadoop/
  install -m 644 "$CONF"/tez/tez-site.xml /opt/tez/conf/
  if [[ -d /opt/hive ]]; then
    install -m 644 "$CONF"/hive/hive-site.xml /opt/hive/conf/
    install -m 755 "$CONF"/hive/hive-env.sh /opt/hive/conf/
  fi
  if [[ -d /opt/spark ]]; then
    install -m 644 "$CONF"/spark/spark-defaults.conf /opt/spark/conf/
    install -m 755 "$CONF"/spark/spark-env.sh /opt/spark/conf/
  fi
  install -m 644 "$CONF"/nftables/bigdata.nft /etc/nftables.conf
  nft -c -f /etc/nftables.conf && systemctl reload-or-restart nftables
  mkdir -p /data/hadoop/{tmp,dfs,yarn,logs,run} /data/hive/{logs,run} /data/spark/logs
  chown -R hadoop:hadoop /data/hadoop /data/hive /data/spark
  chmod 750 /data/hadoop /data/hive /data/spark
  cat >/etc/profile.d/bigdata.sh <<'EOF'
export HADOOP_HOME=/opt/hadoop
export HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
export TEZ_HOME=/opt/tez
export HIVE_HOME=/opt/hive
export SPARK_HOME=/opt/spark
export PATH=$HADOOP_HOME/bin:$HADOOP_HOME/sbin:$HIVE_HOME/bin:$SPARK_HOME/bin:$PATH
EOF
  echo "  configuration installed from $CONF"
}

[[ $(id -u) == 0 ]] || { echo "run as root" >&2; exit 1; }
case ${1:-all} in
  hadoop) install_hadoop ;;
  tez)    install_tez ;;
  hive)   install_hive ;;
  spark)  install_spark ;;
  conf)   install_conf ;;
  all)    install_hadoop; install_tez; install_hive; install_spark; install_conf ;;
  *) echo "usage: $0 [hadoop|tez|hive|spark|conf|all]" >&2; exit 2 ;;
esac
