#!/usr/bin/env bash
# Print Markdown release notes for a tag from the Conventional Commit subjects since the previous v* tag.
# Usage: scripts/release-notes.sh <tag>
set -euo pipefail

if [[ $# -ne 1 ]]; then
    echo "Usage: scripts/release-notes.sh <tag>" >&2
    exit 2
fi
tag="$1"
previous="$(git describe --tags --abbrev=0 --match 'v*' "$tag^" 2>/dev/null || true)"
range="${previous:+$previous..}$tag"
subjects="$(git log --no-merges --format=%s "$range")"

section() {
    local title="$1" pattern="$2" lines
    lines="$(grep -E "$pattern" <<<"$subjects" | sed -E 's/^[a-z]+(\([^)]*\))?!?: */- /' || true)"
    if [[ -n "$lines" ]]; then
        printf '## %s\n\n%s\n\n' "$title" "$lines"
    fi
}

section "Features" '^feat(\([^)]*\))?!?:'
section "Fixes" '^fix(\([^)]*\))?!?:'
section "Other changes" '^(refactor|perf|docs|chore|ci|test|build|style)(\([^)]*\))?!?:'
if [[ -n "$previous" ]]; then
    echo "**Full changelog:** https://github.com/wenfengwang/opendive/compare/$previous...$tag"
fi
