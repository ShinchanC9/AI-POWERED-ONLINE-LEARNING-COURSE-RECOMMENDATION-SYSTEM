#!/usr/bin/env bash
# Start / stop / inspect the single-node Big Data services inside WSL.
# Runs as the hadoop user. Profiles are cumulative so only what is needed
# uses memory:
#   storage : HDFS (NameNode, DataNode, SecondaryNameNode)
#   compute : storage + YARN (ResourceManager, NodeManager)
#   hive    : compute + Hive Metastore + HiveServer2
#
#   cluster.sh start [storage|compute|hive]   (default compute)
#   cluster.sh stop
#   cluster.sh status
#   cluster.sh audit     # every listener must be loopback, except the known
#                        # wildcard ShuffleHandler, which the nft guard covers
set -euo pipefail
source /etc/profile.d/bigdata.sh

HDFS_DAEMONS=(namenode datanode secondarynamenode)
YARN_DAEMONS=(resourcemanager nodemanager)
# Hadoop 3.4's ShuffleHandler has no bind-address setting (listens on 0.0.0.0).
KNOWN_WILDCARD=(13562)

running() { jps | awk '{print tolower($2)}' | grep -qx "$1"; }

# Hive services both show as "RunJar" in jps, so they are tracked by PID file.
HIVE_RUN=/data/hive/run
HIVE_LOG=/data/hive/logs
hive_pid() { local f=$HIVE_RUN/$1.pid; [[ -f $f ]] && kill -0 "$(cat "$f")" 2>/dev/null && cat "$f"; }

start_hive_service() {  # service heap_mb port
  local svc=$1 heap=$2 port=$3
  if hive_pid "$svc" >/dev/null; then echo "  $svc already running"; return; fi
  mkdir -p "$HIVE_RUN" "$HIVE_LOG"
  HADOOP_HEAPSIZE=$heap setsid nohup /opt/hive/bin/hive --service "$svc" \
    </dev/null >"$HIVE_LOG/$svc.out" 2>&1 &
  echo $! >"$HIVE_RUN/$svc.pid"
  for _ in $(seq 90); do
    ss -ltnH "sport = :$port" | grep -q . && { echo "  $svc started (port $port)"; return; }
    kill -0 "$(cat "$HIVE_RUN/$svc.pid")" 2>/dev/null || break
    sleep 2
  done
  echo "  $svc failed to start; see $HIVE_LOG/$svc.out" >&2; return 1
}

stop_hive_service() {
  local pid; pid=$(hive_pid "$1") || return 0
  # The PID is the launcher; kill its whole session (setsid made it the leader).
  pkill -TERM -s "$pid" 2>/dev/null || kill "$pid"
  for _ in $(seq 15); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
  pkill -KILL -s "$pid" 2>/dev/null || true
  rm -f "$HIVE_RUN/$1.pid"; echo "  $1 stopped"
}

start_daemon() {  # tool daemon
  # setsid: a new session, so the daemon does not get the SIGHUP that WSL
  # sends when the wsl.exe session which launched it ends.
  if running "$2"; then echo "  $2 already running"
  else setsid "$1" --daemon start "$2" </dev/null; echo "  $2 started"; fi
}

wait_hdfs() {
  for _ in $(seq 60); do
    hdfs dfsadmin -safemode get 2>/dev/null | grep -q "OFF" && return 0
    sleep 2
  done
  echo "HDFS did not leave safe mode in time" >&2; return 1
}

start() {
  local profile=${1:-compute}
  [[ $profile =~ ^(storage|compute|hive)$ ]] || { echo "unknown profile: $profile" >&2; exit 2; }
  echo "HDFS:"; for d in "${HDFS_DAEMONS[@]}"; do start_daemon hdfs "$d"; done
  wait_hdfs && echo "  out of safe mode"
  if [[ $profile != storage ]]; then
    echo "YARN:"; for d in "${YARN_DAEMONS[@]}"; do start_daemon yarn "$d"; done
  fi
  if [[ $profile == hive ]]; then
    echo "Hive:"
    start_hive_service metastore 512 9083
    start_hive_service hiveserver2 1024 10000
  fi
}

stop() {
  stop_hive_service hiveserver2; stop_hive_service metastore
  for d in "${YARN_DAEMONS[@]}"; do running "$d" && yarn --daemon stop "$d" || true; done
  for d in secondarynamenode datanode namenode; do running "$d" && hdfs --daemon stop "$d" || true; done
  echo "stopped"
}

status() {
  jps | grep -v -w -e Jps -e RunJar | sort -k2 || true
  local svc pid
  for svc in metastore hiveserver2; do pid=$(hive_pid $svc) && echo "$pid Hive-$svc"; done
  free -m | awk 'NR==2{printf "memory: %d MB used of %d MB\n", $3, $2}'
}

audit() {
  local bad=0 addr host port
  # Addresses on the lo interface (127.0.0.0/8, ::1, and WSL's DNS-tunnel
  # 10.255.255.254) are not reachable from another machine.
  local lo_addrs
  lo_addrs=" $(ip -br addr show lo | cut -d' ' -f3- | sed 's#/[0-9]*##g') "
  while read -r addr; do
    port=${addr##*:}
    host=${addr%:*}; host=${host%%\%*}; host=${host#[}; host=${host%]}
    case $host in
      # ::ffff:127.x is IPv4 loopback on a dual-stack Java socket (Hive services).
      127.*|::1|::ffff:127.*) echo "  ok        $addr" ;;
      *) if [[ $lo_addrs == *" $host "* ]]; then echo "  ok        $addr (lo)"; continue; fi
        if [[ " ${KNOWN_WILDCARD[*]} " == *" $port "* ]]; then
          echo "  guarded   $addr (wildcard bind, nft guard drops non-loopback)"
        else
          echo "  EXPOSED   $addr"; bad=1
        fi ;;
    esac
  done < <(ss -ltnH | awk '{print $4}' | sort -u)
  if systemctl is-active --quiet nftables && grep -q bigdata_guard /etc/nftables.conf; then
    echo "  nft guard active"
  else
    echo "  nft guard NOT active" >&2; bad=1
  fi
  return $bad
}

case ${1:-status} in
  start)  start "${2:-compute}" ;;
  stop)   stop ;;
  status) status ;;
  audit)  audit ;;
  *) echo "usage: $0 start [storage|compute|hive] | stop | status | audit" >&2; exit 2 ;;
esac
