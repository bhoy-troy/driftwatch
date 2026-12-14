#!/usr/bin/env bash
# Refresh report data in a container (ephemeral host data dir), publish to S3
# (or a local path), then delete the local data dir only after publish succeeds.
#
# Env:
#   DRIFTWATCH_IMAGE                default: "driftwatch"
#   DRIFTWATCH_DATA_DIR             ephemeral host dir mounted at /app/data
#                                   default: /tmp/driftwatch
#   DRIFTWATCH_S3_URI               preferred S3 destination:
#                                   - s3://bucket/prefix/  → aws s3 sync of DATA_DIR
#                                   - s3://bucket/key.json → aws s3 cp report-cache.json
#   DRIFTWATCH_REPORT_CACHE_OUTPUT  fallback destination (same S3 rules, or a
#                                   local file path). If both S3_URI and this are
#                                   empty, refresh leaves files in DATA_DIR and
#                                   does not delete it.
#
# Usage (from repo root or anywhere):
#   ./scripts/publish_report.sh                        # full refresh + publish
#   ./scripts/publish_report.sh --sync-only            # push existing cache to MongoDB
#   DRIFTWATCH_S3_URI=s3://bucket/driftwatch/ ./scripts/publish_report.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "ROOT -> ${ROOT}"
cd "$ROOT"

IMAGE="${DRIFTWATCH_IMAGE:-driftwatch}"
DATA_DIR="${DRIFTWATCH_DATA_DIR:-/tmp/driftwatch}"
OUTPUT="${DRIFTWATCH_S3_URI:-${DRIFTWATCH_REPORT_CACHE_OUTPUT:-}}"
CACHE_FILE="${DATA_DIR}/report-cache.json"
SEED_IGNORE="${ROOT}/data/ignore.txt"

prepare_data_dir() {
  mkdir -p "$DATA_DIR"

  # Fresh working tree for this run (ignore missing contents).
  find "$DATA_DIR" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
  if [[ -f "$SEED_IGNORE" ]]; then
    cp "$SEED_IGNORE" "${DATA_DIR}/ignore.txt"
  fi
}

cleanup_data_dir() {
  rm -rf "$DATA_DIR"
}

publish_s3() {
  local dest="$1"
  if ! command -v aws >/dev/null 2>&1; then
    echo "error: aws CLI required to publish to ${dest}" >&2
    exit 1
  fi
  if [[ "$dest" == *.json ]]; then
    aws s3 cp "$CACHE_FILE" "$dest"
  else
    # Treat as a prefix; ensure a trailing slash for sync.
    local prefix="$dest"
    [[ "$prefix" == */ ]] || prefix="${prefix}/"
    aws s3 sync "${DATA_DIR}/" "$prefix"
  fi
  echo "published ${DATA_DIR} → ${dest}"
}

publish_local() {
  local dest="$1"
  mkdir -p "$(dirname "$dest")"
  cp "$CACHE_FILE" "$dest"
  echo "published ${CACHE_FILE} → ${dest}"
}

publish_mongo() {
  local json_file="$1"
  if [[ ! -f "$json_file" ]]; then
    echo "error: ${json_file} not found" >&2
    exit 1
  fi
  echo "Building image..."
  podman build -q -t "$IMAGE" "$ROOT"
  podman run --rm \
    -v "$(dirname "$json_file"):/app/data:Z" \
    ${DRIFTWATCH_MONGO_URI:+--env "DRIFTWATCH_MONGO_URI=${DRIFTWATCH_MONGO_URI}"} \
    "$IMAGE" \
    python -c "
import json, sys
sys.path.insert(0, '.')
from backend.config import Settings
from backend.services.cache import TTLCache
data = json.loads(open('/app/data/$(basename "$json_file")').read())
s = Settings()
c = TTLCache(uri=s.mongo_uri, ttl_seconds=s.cache_ttl_minutes * 60)
c.clear()
c.set('report_json', data)
c.close()
print(f'Published {len(data.get(\"packages\", []))} packages to MongoDB')
"
}

# --sync-only: push existing cache file to MongoDB without refreshing
if [[ "${1:-}" == "--sync-only" ]]; then
  CACHE_SRC="${2:-${DATA_DIR}/report-cache.json}"
  publish_mongo "$CACHE_SRC"
  exit 0
fi

prepare_data_dir

export DRIFTWATCH_DATA_DIR="$DATA_DIR"

echo "Building image..."
podman build -q -t "$IMAGE" "$ROOT"

podman run --rm --userns=keep-id -v "${DATA_DIR}:/app/data:Z" \
  ${DRIFTWATCH_MONGO_URI:+--env "DRIFTWATCH_MONGO_URI=${DRIFTWATCH_MONGO_URI}"} \
  "$IMAGE" \
  sh -c 'python scripts/refresh_packages.py && python scripts/refresh_report.py'

if [[ ! -f "$CACHE_FILE" ]]; then
  echo "error: refresh finished but ${CACHE_FILE} is missing" >&2
  exit 1
fi

if [[ -z "$OUTPUT" || "$OUTPUT" == "$CACHE_FILE" ]]; then
  echo "report ready at ${CACHE_FILE} (DATA_DIR kept; no publish destination set)"
  exit 0
fi

if [[ "$OUTPUT" == s3://* ]]; then
  publish_s3 "$OUTPUT"
else
  publish_local "$OUTPUT"
fi

if [[ -n "${DRIFTWATCH_S3_URI:-}" ]]; then
  aws s3 sync "${DATA_DIR}" "${DRIFTWATCH_S3_URI}"
fi


# Only remove local data after a successful publish.
cleanup_data_dir
echo "cleaned up ${DATA_DIR}"
