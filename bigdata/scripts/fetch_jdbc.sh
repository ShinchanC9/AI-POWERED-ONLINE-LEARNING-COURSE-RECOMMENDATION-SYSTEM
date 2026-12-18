#!/usr/bin/env bash
# Download the PostgreSQL JDBC driver from Maven Central and verify it: SHA-1 (the
# checksum Central publishes) and the OpenPGP signature of the pgjdbc release key.
#
#   fetch_jdbc.sh <dest_dir> [version]
set -euo pipefail

dest=$1; v=${2:-42.7.15}
# pgjdbc releases <pgjdbc-releases@jdbc.postgresql.org>
FPR=86C0144909739E0EE3D1B545305F296EAC47556B
base=https://repo1.maven.org/maven2/org/postgresql/postgresql/$v
jar=postgresql-$v.jar
mkdir -p "$dest"; cd "$dest"

for s in "" .sha1 .asc; do curl -fsSL --retry 3 -o "$jar$s" "$base/$jar$s"; done
[[ $(cut -c1-40 "$jar.sha1") == "$(sha1sum "$jar" | cut -d' ' -f1)" ]] \
  || { echo "SHA-1 MISMATCH for $jar" >&2; rm -f "$jar"; exit 1; }

gnupg=$(mktemp -d); trap 'rm -rf "$gnupg"' EXIT
# keys.openpgp.org strips user IDs that were not confirmed, which gpg refuses; the
# Ubuntu keyserver serves the full key. The fingerprint pin is what makes it trusted.
curl -fsS --max-time 30 -o "$gnupg/key.asc" \
  "https://keyserver.ubuntu.com/pks/lookup?op=get&options=mr&search=0x$FPR"
gpg --homedir "$gnupg" --batch --quiet --import "$gnupg/key.asc" 2>/dev/null
out=$(gpg --homedir "$gnupg" --batch --status-fd 1 --verify "$jar.asc" "$jar" 2>/dev/null || true)
grep -q "^\[GNUPG:\] VALIDSIG $FPR " <<<"$out" \
  || { echo "GPG SIGNATURE FAILED for $jar" >&2; rm -f "$jar"; exit 1; }
echo "OK $jar sha1 + signature by pgjdbc releases ($FPR)"
