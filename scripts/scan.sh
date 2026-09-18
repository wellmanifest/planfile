#!/usr/bin/env bash
# Reference detection script for the PLANFILE-INDEX standard.
# See ../docs/standard/PLANFILE-INDEX.md for the format this feeds.
#
# Usage: scripts/scan.sh [workspace_root]
# Prints one TSV line per checked-out repo: name, remote, implemented, ci_sync, prefix,
# project, next_id.
set -euo pipefail

workspace_root="${1:-.}"
cd "$workspace_root"

for d in */; do
  repo="${d%/}"
  [ -d "$repo/.git" ] || continue

  remote=$(git -C "$repo" remote get-url origin 2>/dev/null || true)

  implemented="false"
  [ -f "$repo/.planfile/config.yaml" ] && implemented="true"

  ci_sync="false"
  [ -f "$repo/.github/workflows/planfile-github-sync.yml" ] && ci_sync="true"

  prefix="-"; project="-"; next_id="-"
  if [ "$implemented" = "true" ]; then
    prefix=$(grep -E "^prefix:" "$repo/.planfile/config.yaml" | awk '{print $2}')
    project=$(grep -E "^project:" "$repo/.planfile/config.yaml" | awk '{print $2}')
    next_id=$(grep -E "^next_id:" "$repo/.planfile/config.yaml" | awk '{print $2}')
  fi

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$repo" "$remote" "$implemented" "$ci_sync" "$prefix" "$project" "$next_id"
done
