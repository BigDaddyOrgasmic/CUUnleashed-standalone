#!/bin/sh
# Fails when the branch modifies a file outside software/android that UPSTREAM.md
# does not declare, so the upstream surface stays a known, reviewable list.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/../../.." && pwd)
cd "$root"

base=$(git merge-base HEAD origin/main 2>/dev/null || git merge-base HEAD v2.2.0)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

sed -n 's/^- `\([^`]*\)`.*/\1/p' UPSTREAM.md | sort -u > "$work/listed"
git diff --diff-filter=M --name-only "$base"..HEAD | grep -v '^software/android/' | sort -u \
  > "$work/changed"

undeclared=$(comm -23 "$work/changed" "$work/listed")
stale=$(comm -13 "$work/changed" "$work/listed")

[ -z "$undeclared" ] || {
  echo "modified but not in UPSTREAM.md:"
  printf '%s\n' "$undeclared"
  exit 1
}
[ -z "$stale" ] || echo "note: UPSTREAM.md lists files this branch no longer touches:" && printf '%s\n' "$stale"
echo "upstream surface ok: $(wc -l < "$work/changed") files"
