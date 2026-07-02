#!/usr/bin/env bash
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
P17_DIR="${P17_DIR:-$ROOT_DIR/07_laptop_traceability_service}"
BOARD_DIR="${BOARD_DIR:-$ROOT_DIR/04_board_local_service/board_local_demo_freeze}"

APPLY=0
SKIP_BOARD=0
SKIP_HEALTH=0

usage() {
  cat <<'USAGE'
Usage: ./deploy_demo.sh [--apply] [--skip-board] [--skip-health]

Dry-run is the default. Use --apply to execute copy/restart/check steps.

Important environment variables:
  BOARD_TARGET          Optional board target, for example root@192.168.1.10:/root/project/preView_board_local_demo_freeze
  BOARD_RESTART_CMD     Optional remote restart command. Defaults to restarting board-local services.
  P17_REMOTE_TARGET     Optional P17 target, for example user@host:/opt/p17_laptop_traceability
  P17_REMOTE_RESTART_CMD Optional remote command to restart P17.
  P17_BASE_URL          Local P17 health URL base. Defaults to http://127.0.0.1:${P17_PORT:-18080}
USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --skip-board) SKIP_BOARD=1 ;;
    --skip-health) SKIP_HEALTH=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

run() {
  if [ "$APPLY" -eq 1 ]; then
    "$@"
  else
    printf '+'
    printf ' %q' "$@"
    printf '\n'
  fi
}

run_remote() {
  host="$1"
  command="$2"
  if [ "$APPLY" -eq 1 ]; then
    ssh "$host" "$command"
  else
    printf '+ ssh %q %q\n' "$host" "$command"
  fi
}

sync_dir() {
  source_dir="$1"
  target="$2"
  if command -v rsync >/dev/null 2>&1; then
    run rsync -az "$source_dir"/ "$target"/
  else
    run scp -r "$source_dir"/. "$target"/
  fi
}

split_target_host() {
  printf '%s' "$1" | sed 's/:.*$//'
}

split_target_path() {
  printf '%s' "$1" | sed 's/^[^:]*://'
}

echo "Demo deployment orchestrator"
if [ "$APPLY" -eq 1 ]; then
  echo "Mode: apply"
else
  echo "Mode: dry-run. Add --apply to execute."
fi

echo "P17 service dir: $P17_DIR"
echo "P17 local runner: $P17_DIR/run_p17_laptop_server.sh"

if [ -n "${P17_REMOTE_TARGET:-}" ]; then
  echo "Syncing P17 service to $P17_REMOTE_TARGET"
  sync_dir "$P17_DIR" "$P17_REMOTE_TARGET"
  if [ -n "${P17_REMOTE_RESTART_CMD:-}" ]; then
    p17_host=$(split_target_host "$P17_REMOTE_TARGET")
    run_remote "$p17_host" "$P17_REMOTE_RESTART_CMD"
  else
    echo "P17_REMOTE_RESTART_CMD not set; start with: bash $P17_DIR/run_p17_laptop_server.sh"
  fi
else
  echo "P17_REMOTE_TARGET not set; leaving P17 files local."
fi

if [ "$SKIP_BOARD" -eq 0 ]; then
  if [ -n "${BOARD_TARGET:-}" ]; then
    board_host=$(split_target_host "$BOARD_TARGET")
    board_path=$(split_target_path "$BOARD_TARGET")
    echo "Syncing board demo to $BOARD_TARGET"
    sync_dir "$BOARD_DIR" "$BOARD_TARGET"
    board_restart="${BOARD_RESTART_CMD:-systemctl restart board-local-demo.service board-local-client.service}"
    run_remote "$board_host" "chmod +x '$board_path/cold_start_check.sh' '$board_path/onekey_start_board_local_demo.sh' || true"
    run_remote "$board_host" "$board_restart"
    run_remote "$board_host" "cd '$board_path' && ./cold_start_check.sh"
  else
    echo "BOARD_TARGET not set; skipping board copy/restart/cold_start_check.sh."
  fi
fi

if [ "$SKIP_HEALTH" -eq 0 ]; then
  echo "Running local traceability service health check"
  run "$P17_DIR/check_p17_demo_health.sh"
fi

echo "Deployment script finished."
