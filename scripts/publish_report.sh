#!/usr/bin/env bash
# Rebuild report-cache.json via the compose refresh service, then publish it.
#
# Env:
#   DRIFTWATCH_COMPOSE_CMD          default: "podman compose"
#                                   (set to "docker compose" when needed)
#   DRIFTWATCH_REPORT_CACHE_OUTPUT  local path or s3://bucket/key
#                                   If unset/empty, refresh leaves the file in
#                                   data/report-cache.json and nothing is copied.
#
# Usage (from repo root or anywhere):
#   ./scripts/publish_report.sh
#   DRIFTWATCH_REPORT_CACHE_OUTPUT=s3://bucket/key ./scripts/publish_report.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

COMPOSE_CMD="${DRIFTWATCH_COMPOSE_CMD:-podman compose}"
OUTPUT="${DRIFTWATCH_REPORT_CACHE_OUTPUT:-}"
SRC="${ROOT}/data/report-cache.json"

# Word-split intentionally so "podman compose" / "docker compose" work.
# shellcheck disable=SC2086
${COMPOSE_CMD} run --rm refresh

if [[ ! -f "$SRC" ]]; then
  echo "error: refresh finished but ${SRC} is missing" >&2
  exit 1
fi

if [[ -z "$OUTPUT" || "$OUTPUT" == "$SRC" ]]; then
  echo "report ready at ${SRC}"
  exit 0
fi

if [[ "$OUTPUT" == s3://* ]]; then
  if ! command -v aws >/dev/null 2>&1; then
    echo "error: aws CLI required to publish to ${OUTPUT}" >&2
    exit 1
  fi
  aws s3 cp "$SRC" "$OUTPUT"
  echo "published ${SRC} → ${OUTPUT}"
  exit 0
fi

mkdir -p "$(dirname "$OUTPUT")"
cp "$SRC" "$OUTPUT"
echo "published ${SRC} → ${OUTPUT}"
