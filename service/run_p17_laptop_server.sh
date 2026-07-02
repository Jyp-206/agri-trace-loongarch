#!/usr/bin/env bash
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

export P17_LOCAL_CONFIG_FILE="${P17_LOCAL_CONFIG_FILE:-$SCRIPT_DIR/p17_local_config.sh}"
if [ -f "$P17_LOCAL_CONFIG_FILE" ]; then
  echo "Loading local P17 config: $P17_LOCAL_CONFIG_FILE"
  set -a
  # shellcheck disable=SC1090
  source "$P17_LOCAL_CONFIG_FILE"
  set +a
else
  echo "Local P17 config not found, using process environment and template fallback."
  echo "To enable DeepSeek automatically, copy p17_local_config.example.sh to p17_local_config.sh."
fi

if [ -z "${P17_PUBLIC_BASE_URL:-}" ]; then
  echo "ERROR: set P17_PUBLIC_BASE_URL to the public HTTPS tunnel URL before starting."
  echo "Example: P17_PUBLIC_BASE_URL=https://trace.example.com bash run_p17_laptop_server.sh"
  exit 2
fi

export P17_HOST="${P17_HOST:-0.0.0.0}"
export P17_PORT="${P17_PORT:-18080}"
export P17_DATA_DIR="${P17_DATA_DIR:-$SCRIPT_DIR/data}"
export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"

echo "Starting P17 laptop traceability service"
echo "Local URL:  http://127.0.0.1:$P17_PORT"
echo "Public URL: $P17_PUBLIC_BASE_URL"
echo "Data dir:   $P17_DATA_DIR"
if [ "${P17_AI_ADVICE_ENABLED:-}" = "1" ]; then
  echo "AI advice: enabled"
else
  echo "AI advice: template fallback unless P17_AI_ADVICE_ENABLED=1"
fi
export DEEPSEEK_MODEL="${DEEPSEEK_MODEL:-deepseek-v4-flash}"
export DEEPSEEK_BASE_URL="${DEEPSEEK_BASE_URL:-https://api.deepseek.com}"
echo "DeepSeek model: $DEEPSEEK_MODEL"
echo "DeepSeek base:  $DEEPSEEK_BASE_URL"
if [ -n "${DEEPSEEK_API_KEY:-}" ]; then
  echo "DeepSeek key:   configured"
else
  echo "DeepSeek key:   missing"
fi
if [ -n "${P17_AMAP_KEY:-}" ]; then
  echo "AMap key:       configured"
else
  echo "AMap key:       missing"
fi

exec python3 -m laptop_traceability.server
