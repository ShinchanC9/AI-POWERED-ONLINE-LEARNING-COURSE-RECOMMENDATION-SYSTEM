#!/usr/bin/env bash
# Download an Apache release and verify it before use: the checksum (SHA-512, or
# SHA-256 where the project publishes only that, e.g. Hive) from the canonical
# site (never the mirror) and a GPG signature checked against the project's KEYS.
# A tarball already present is re-verified rather than downloaded again.
#
#   fetch_verify.sh <dest_dir> <tarball_url> <canonical_base_url> <keys_url>
#
# Exits non-zero, and deletes the tarball, if either check fails.
set -euo pipefail

dest=$1; url=$2; canon=$3; keys=$4
name=$(basename "$url")
mkdir -p "$dest"; cd "$dest"

[[ -s $name ]] || curl -fsSL --retry 3 -o "$name" "$url"
curl -fsSL --retry 3 -o "$name.asc" "$canon/$name.asc"
curl -fsSL --retry 3 -o "$name.KEYS" "$keys"

if curl -fsSL --retry 3 -o "$name.sha512" "$canon/$name.sha512" 2>/dev/null; then
  algo=512; hexlen=128
else
  curl -fsSL --retry 3 -o "$name.sha256" "$canon/$name.sha256"; algo=256; hexlen=64
fi
# Checksum files come in GNU ("hash  file") and BSD ("SHA512 (file) = hash")
# layouts, sometimes wrapped; take the hex digest wherever it is.
want=$(tr -d ' \n\r\t' < "$name.sha$algo" | grep -oiE "[0-9a-f]{$hexlen}" | head -1 | tr 'A-F' 'a-f')
have=$(sha${algo}sum "$name" | cut -d' ' -f1)
if [[ -z "$want" || "$want" != "$have" ]]; then
  echo "SHA-$algo MISMATCH for $name" >&2; rm -f "$name"; exit 1
fi

gnupg=$(mktemp -d); trap 'rm -rf "$gnupg"' EXIT
gpg --homedir "$gnupg" --batch --quiet --import "$name.KEYS" 2>/dev/null
if ! gpg --homedir "$gnupg" --batch --verify "$name.asc" "$name" 2>"$name.gpg.log"; then
  echo "GPG SIGNATURE FAILED for $name" >&2; cat "$name.gpg.log" >&2; rm -f "$name"; exit 1
fi
signer=$(grep -oE 'Good signature from "[^"]+"' "$name.gpg.log" | head -1)
echo "OK $name sha$algo=${have:0:16}... $signer"
