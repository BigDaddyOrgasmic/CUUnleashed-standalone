#!/bin/sh
# Downloads the pinned upstream BLE contract headers and verifies them.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/../../.." && pwd)
cd "$root"
[ -z "$(git status --porcelain)" ] || [ "${ALLOW_DIRTY:-0}" = 1 ] \
  || { echo "dirty tree; commit or stash first"; exit 1; }

mkdir -p .cache
pin=software/android/upstream.json
tag=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["tag"])' "$pin")
python3 -c 'import json,sys
for path, sha in json.load(open(sys.argv[1]))["headers"].items():
    print(sha, path)' "$pin" > .cache/upstream-headers.txt

mkdir -p .cache/upstream
while read -r sha path; do
  url="https://raw.githubusercontent.com/SecLabz/ChameleonUnleashed/${tag}/firmware/${path}"
  header=".cache/upstream/firmware/${path}"
  mkdir -p "$(dirname "$header")"
  curl -fL --retry 3 -o "$header" "$url"
  echo "$sha  $header"
done < .cache/upstream-headers.txt | sha256sum -c -
echo "pinned upstream ready: $tag"
