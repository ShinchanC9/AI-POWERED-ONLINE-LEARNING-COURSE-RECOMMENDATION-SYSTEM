#!/usr/bin/env bash
# Generate the hive_ms PostgreSQL password and put it in the Hadoop credential
# store that hive-site.xml reads (alias javax.jdo.option.ConnectionPassword).
#
#   metastore_secret.sh create   # new random password -> ~/.secrets/hive_ms.pw + hive.jceks
#   metastore_secret.sh shred    # delete the plaintext once PostgreSQL has the verifier
#
# The keystore uses Hadoop's default store password, which only obfuscates: the real
# protection is the file mode (600, in a 700 directory owned by hadoop) inside a distro
# that accepts no inbound connections. Re-run "create" to rotate.
set -euo pipefail
source /etc/profile.d/bigdata.sh
umask 077

DIR=$HOME/.secrets
PW=$DIR/hive_ms.pw
STORE=$DIR/hive.jceks
ALIAS=javax.jdo.option.ConnectionPassword

case ${1:-} in
  create)
    mkdir -p "$DIR"; chmod 700 "$DIR"
    # 40 characters from [A-Za-z0-9], about 238 bits. (Not "tr </dev/urandom | head":
    # under pipefail, tr's SIGPIPE silently ends the script.)
    python3 -c 'import secrets, string, sys
a = string.ascii_letters + string.digits
sys.stdout.write("".join(secrets.choice(a) for _ in range(40)))' >"$PW"
    rm -f "$STORE" "$DIR/.hive.jceks.crc"
    # -value is visible in the process list for the second the JVM runs; this
    # distro runs only the hadoop user's processes, and stdin input needs a TTY.
    hadoop credential create "$ALIAS" -value "$(cat "$PW")" -provider "jceks://file$STORE" >/dev/null 2>&1
    chmod 600 "$STORE"
    aliases=$(hadoop credential list -provider "jceks://file$STORE" 2>/dev/null)
    # JCEKS stores aliases lower-cased (lookups are case-insensitive).
    grep -qix "$ALIAS" <<<"$aliases" || { echo "alias missing from $STORE" >&2; exit 1; }
    echo "credential store ready: $STORE"
    ;;
  shred)
    [[ -f $PW ]] && shred -u "$PW" && echo "plaintext removed" || echo "no plaintext present"
    ;;
  *) echo "usage: $0 create|shred" >&2; exit 2 ;;
esac
