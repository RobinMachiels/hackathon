#!/usr/bin/env bash
set -euo pipefail

# In non-interactive shells, backgrounded scripts (&) inherit SIGINT=SIG_IGN per POSIX,
# causing bash to ignore `trap ... INT`. Reset SIGINT to SIG_DFL and re-exec once if needed.
if [[ -z "${_MASTER_BOX_SIGINT_READY:-}" ]] && command -v python3 >/dev/null 2>&1; then
  if python3 -c "import signal, sys; sys.exit(0 if signal.getsignal(signal.SIGINT) == signal.SIG_IGN else 1)" 2>/dev/null; then
    export _MASTER_BOX_SIGINT_READY=1
    exec python3 -c "import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp('bash', ['bash', sys.argv[1], *sys.argv[2:]])" "$0" "$@"
  fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

NO_FRONTEND=false
NO_RIG_AGENT=false
PORT=8000
FRONTEND_PORT=4200

usage() {
  cat <<'EOF'
Usage: start_master_box.sh [options]

Options:
  --no-frontend            Do not start the Angular dev dashboard
  --no-rig-agent           Do not start the local rig_agent process
  --port <port>            FastAPI/uvicorn port (default: 8000)
  --frontend-port <port>   Angular dev server port (default: 4200)
  -h, --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-frontend)
      NO_FRONTEND=true
      shift
      ;;
    --no-rig-agent)
      NO_RIG_AGENT=true
      shift
      ;;
    --port)
      [[ $# -ge 2 ]] || { echo "Error: --port requires a value" >&2; exit 2; }
      PORT="$2"
      shift 2
      ;;
    --port=*)
      PORT="${1#*=}"
      shift
      ;;
    --frontend-port)
      [[ $# -ge 2 ]] || { echo "Error: --frontend-port requires a value" >&2; exit 2; }
      FRONTEND_PORT="$2"
      shift 2
      ;;
    --frontend-port=*)
      FRONTEND_PORT="${1#*=}"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown option '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$PORT" =~ ^[0-9]+$ ]] || [[ "$PORT" -lt 1 || "$PORT" -gt 65535 ]]; then
  echo "Error: Invalid --port '$PORT'" >&2
  exit 2
fi
if ! [[ "$FRONTEND_PORT" =~ ^[0-9]+$ ]] || [[ "$FRONTEND_PORT" -lt 1 || "$FRONTEND_PORT" -gt 65535 ]]; then
  echo "Error: Invalid --frontend-port '$FRONTEND_PORT'" >&2
  exit 2
fi

VENV_DIR="$REPO_ROOT/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
VENV_UVICORN="$VENV_DIR/bin/uvicorn"

if [[ ! -x "$VENV_PYTHON" ]]; then
  echo "Error: Python virtualenv not found at '$VENV_DIR'." >&2
  echo "Create it and install dependencies first:" >&2
  echo "  cd \"$REPO_ROOT\" && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
if [[ ! -x "$VENV_UVICORN" ]]; then
  echo "Error: uvicorn not found in '$VENV_DIR/bin'." >&2
  echo "Install dependencies first:" >&2
  echo "  cd \"$REPO_ROOT\" && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

# Default MASTER_COOKIE_SECURE=false for plain LAN HTTP unless already set in env or .env.
ENV_FILE="$REPO_ROOT/.env"
if [[ -z "${MASTER_COOKIE_SECURE:-}" ]]; then
  if [[ ! -f "$ENV_FILE" ]] || ! grep -Eq '^[[:space:]]*MASTER_COOKIE_SECURE=' "$ENV_FILE"; then
    export MASTER_COOKIE_SECURE=false
  fi
fi

CHILD_PIDS=()
TEMP_PROXY_FILE=""
CLEANED_UP=0

stop_pid_tree() {
  local pid="$1"
  if command -v pkill >/dev/null 2>&1; then
    pkill -TERM -P "$pid" >/dev/null 2>&1 || true
  fi
  if kill -0 "$pid" >/dev/null 2>&1; then
    kill -TERM "$pid" >/dev/null 2>&1 || true
  fi
}

cleanup() {
  local exit_code=$?
  if [[ "$CLEANED_UP" -eq 1 ]]; then
    return
  fi
  CLEANED_UP=1

  if [[ ${#CHILD_PIDS[@]} -gt 0 ]]; then
    echo ""
    echo "Shutting down Master Box services..."
    for ((i=${#CHILD_PIDS[@]}-1; i>=0; i--)); do
      stop_pid_tree "${CHILD_PIDS[$i]}"
    done

    local deadline=$((SECONDS + 5))
    while [[ $SECONDS -lt $deadline ]]; do
      local any_alive=0
      for pid in "${CHILD_PIDS[@]}"; do
        if kill -0 "$pid" >/dev/null 2>&1; then
          any_alive=1
          break
        fi
      done
      [[ "$any_alive" -eq 0 ]] && break
      sleep 0.2
    done

    for pid in "${CHILD_PIDS[@]}"; do
      if kill -0 "$pid" >/dev/null 2>&1; then
        if command -v pkill >/dev/null 2>&1; then
          pkill -KILL -P "$pid" >/dev/null 2>&1 || true
        fi
        kill -KILL "$pid" >/dev/null 2>&1 || true
      fi
      wait "$pid" >/dev/null 2>&1 || true
    done
  fi

  if [[ -n "$TEMP_PROXY_FILE" && -f "$TEMP_PROXY_FILE" ]]; then
    rm -f "$TEMP_PROXY_FILE" || true
  fi

  exit "$exit_code"
}

trap cleanup EXIT INT TERM

cd "$REPO_ROOT"

echo "==> Seeding Master Box database (idempotent)..."
"$VENV_PYTHON" -m src.master.seed

echo "==> Starting Master Box API on 0.0.0.0:${PORT}..."
"$VENV_UVICORN" src.master.app:app --host 0.0.0.0 --port "$PORT" &
UVICORN_PID=$!
CHILD_PIDS+=("$UVICORN_PID")

HEALTH_URL="http://127.0.0.1:${PORT}/api/v1/health"
echo "==> Waiting for API health at ${HEALTH_URL}..."
READY=0
for _ in $(seq 1 60); do
  if ! kill -0 "$UVICORN_PID" >/dev/null 2>&1; then
    echo "Error: Master Box API exited before becoming healthy." >&2
    wait "$UVICORN_PID" || true
    exit 1
  fi
  if "$VENV_PYTHON" -c "import sys, urllib.request; urllib.request.urlopen('${HEALTH_URL}', timeout=1).read()" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.5
done

if [[ "$READY" -ne 1 ]]; then
  echo "Error: Master Box API did not become healthy within 30s at ${HEALTH_URL}." >&2
  exit 1
fi
echo "==> Master Box API is ready."

if [[ "$NO_FRONTEND" == "false" ]]; then
  FRONTEND_DIR="$REPO_ROOT/frontend_wesley"
  if ! command -v npm >/dev/null 2>&1; then
    echo "Error: npm not found on PATH. Install Node.js/npm or pass --no-frontend." >&2
    exit 1
  fi
  if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
    echo "Error: '$FRONTEND_DIR/node_modules' not found. Run 'npm install' in frontend_wesley/ or pass --no-frontend." >&2
    exit 1
  fi

  PROXY_ARGS=()
  if [[ "$PORT" -ne 8000 ]]; then
    TEMP_PROXY_FILE="$(mktemp "${TMPDIR:-/tmp}/ac_livery_proxy.XXXXXX.json")"
    cat >"$TEMP_PROXY_FILE" <<EOF
{
  "/api": {
    "target": "http://127.0.0.1:${PORT}",
    "secure": false,
    "changeOrigin": true
  }
}
EOF
    PROXY_ARGS=(--proxy-config "$TEMP_PROXY_FILE")
    echo "==> Using temporary Angular proxy config targeting http://127.0.0.1:${PORT} (default proxy.conf.json uses :8000)"
  fi

  echo "==> Starting Angular Dashboard on 0.0.0.0:${FRONTEND_PORT}..."
  (
    cd "$FRONTEND_DIR"
    exec npm start -- --host 0.0.0.0 --port "$FRONTEND_PORT" "${PROXY_ARGS[@]}"
  ) &
  CHILD_PIDS+=("$!")
fi

if [[ "$NO_RIG_AGENT" == "false" ]]; then
  RIG_ENV_FILE="$REPO_ROOT/src/rig_agent/.env"
  if [[ -f "$RIG_ENV_FILE" ]]; then
    echo "==> Starting local rig_agent using $RIG_ENV_FILE..."
    "$VENV_PYTHON" -m src.rig_agent --env-file "$RIG_ENV_FILE" &
    CHILD_PIDS+=("$!")
  else
    echo "Note: Local rig_agent skipped because '$RIG_ENV_FILE' does not exist."
    echo "      To enable Rig #1 sync on this machine, copy the example and configure RIG_TOKEN / MASTER_URL / AC_CARS_DIR:"
    echo "        cp \"$REPO_ROOT/src/rig_agent/.env.example\" \"$RIG_ENV_FILE\""
  fi
fi

LAN_IP="$("$VENV_PYTHON" - <<'PY'
import socket
ip = "127.0.0.1"
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    s.connect(("8.8.8.8", 80))
    ip = s.getsockname()[0]
    s.close()
except Exception:
    pass
print(ip)
PY
)"

echo ""
echo "============================================================"
echo " Master Box Running"
echo "------------------------------------------------------------"
if [[ "$NO_FRONTEND" == "false" ]]; then
  echo " Dashboard (Local): http://127.0.0.1:${FRONTEND_PORT}"
  echo " Dashboard (LAN):   http://${LAN_IP}:${FRONTEND_PORT}"
fi
echo " API Docs (Local):  http://127.0.0.1:${PORT}/api/v1/docs"
echo " API Docs (LAN):    http://${LAN_IP}:${PORT}/api/v1/docs"
echo "============================================================"
echo "Press Ctrl+C to stop all services."
echo ""

# Stay alive while uvicorn runs; Ctrl+C triggers cleanup trap.
wait "$UVICORN_PID"
