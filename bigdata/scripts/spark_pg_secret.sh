#!/usr/bin/env bash
# Password of the PostgreSQL role spark_writer, kept in a Hadoop credential store that the
# Spark publishing job reads through Hadoop's Configuration.getPassword (no plaintext at runtime).
#
#   spark_pg_secret.sh create   # new random password -> ~/.secrets/spark_writer.pw + spark.jceks
#   spark_pg_secret.sh shred    # delete the plaintext once PostgreSQL has the verifier
#
# Same protections as metastore_secret.sh: 600 files in a 700 directory, in a distro that
# accepts no inbound connections. Re-run "create" (then bigdata.pg_spark_role) to rotate.
set -euo pipefail
source /etc/profile.d/bigdata.sh
umask 077

DIR=$HOME/.secrets
PW=$DIR/spark_writer.pw
STORE=$DIR/spark.jceks
ALIAS=spark.pg.password

case ${1:-} in
  create)
    mkdir -p "$DIR"; chmod 700 "$DIR"
    python3 -c 'import secrets, string, sys
a = string.ascii_letters + string.digits
sys.stdout.write("".join(secrets.choice(a) for _ in range(40)))' >"$PW"
    rm -f "$STORE" "$DIR/.spark.jceks.crc"
    hadoop credential create "$ALIAS" -value "$(cat "$PW")" -provider "jceks://file$STORE" >/dev/null 2>&1
    chmod 600 "$STORE"
    aliases=$(hadoop credential list -provider "jceks://file$STORE" 2>/dev/null)
    grep -qix "$ALIAS" <<<"$aliases" || { echo "alias missing from $STORE" >&2; exit 1; }
    echo "credential store ready: $STORE"
    ;;
  shred)
    [[ -f $PW ]] && shred -u "$PW" && echo "plaintext removed" || echo "no plaintext present"
    ;;
  *) echo "usage: $0 create|shred" >&2; exit 2 ;;
esac
