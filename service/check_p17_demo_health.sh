#!/usr/bin/env bash
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

P17_LOCAL_CONFIG_FILE="${P17_LOCAL_CONFIG_FILE:-$SCRIPT_DIR/p17_local_config.sh}"
if [ -f "$P17_LOCAL_CONFIG_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$P17_LOCAL_CONFIG_FILE"
  set +a
fi

P17_BASE_URL="${P17_BASE_URL:-http://127.0.0.1:${P17_PORT:-18080}}"
P17_RECORD_ID="${P17_RECORD_ID:-}"

if [ "$#" -gt 0 ]; then
  P17_RECORD_ID="$1"
fi

health_url="$P17_BASE_URL/api/demo-health"
if [ -n "$P17_RECORD_ID" ]; then
  health_url="$health_url?record_id=$P17_RECORD_ID"
fi

tmp_file=$(mktemp)
cleanup() {
  rm -f "$tmp_file"
}
trap cleanup EXIT

echo "Checking traceability service health: $health_url"
curl -fsS --max-time "${P17_HEALTH_TIMEOUT:-8}" "$health_url" -o "$tmp_file"

python3 - "$tmp_file" <<'PY'
import json
import sys

path = sys.argv[1]
with open(path, "r", encoding="utf-8") as handle:
    payload = json.load(handle)

print("record_id:", payload.get("record_id", ""))
print("public_view_url:", payload.get("public_view_url", ""))
for item in payload.get("checks", []):
    status = "PASS" if item.get("ok") else "FAIL"
    print(f"{status:4} {item.get('name', '')}: {item.get('detail', '')}")

if not payload.get("ok"):
    sys.exit(1)
PY
