#!/bin/sh
# Start QuizForge 2 with Uvicorn.
#
#   ./run.sh                          # auto-detect a Python with dependencies
#   ./run.sh --port 8001              # override APP_PORT from .env (-p works too)
#   ./run.sh --host 0.0.0.0           # override APP_HOST from .env (-H works too);
#                                     #   0.0.0.0 = reachable from LAN devices + tunnel
#   PYTHON=/usr/bin/python3 ./run.sh  # force a specific interpreter
#
# Note: plain POSIX sh on purpose — /bin/sh exists on both Linux and Termux,
# unlike /usr/bin/env (missing on Termux), so ./run.sh works everywhere.
set -eu

cd "$(dirname "$0")"

PORT_OVERRIDE=""
HOST_OVERRIDE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --port|-p)
      if [ $# -lt 2 ]; then
        echo "error: $1 requires a port number" >&2
        exit 2
      fi
      PORT_OVERRIDE="$2"
      shift 2
      ;;
    --port=*)
      PORT_OVERRIDE="${1#--port=}"
      shift
      ;;
    --host|-H)
      if [ $# -lt 2 ]; then
        echo "error: $1 requires a host/address" >&2
        exit 2
      fi
      HOST_OVERRIDE="$2"
      shift 2
      ;;
    --host=*)
      HOST_OVERRIDE="${1#--host=}"
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--port <number>|-p <number>] [--host <address>|-H <address>]"
      exit 0
      ;;
    *)
      echo "error: unknown argument: $1" >&2
      echo "Usage: $0 [--port <number>|-p <number>] [--host <address>|-H <address>]" >&2
      exit 2
      ;;
  esac
done
case "$PORT_OVERRIDE" in
  *[!0-9]*)
    echo "error: invalid port: $PORT_OVERRIDE" >&2
    exit 2
    ;;
esac

pick_python() {
  if [ -n "${PYTHON:-}" ]; then
    echo "$PYTHON"
    return
  fi
  for candidate in /usr/bin/python3 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
      && "$candidate" -c "import fastapi, sqlalchemy, uvicorn" >/dev/null 2>&1 \
      && "$candidate" -c "import pydantic; assert int(pydantic.VERSION.split('.')[0]) >= 2" >/dev/null 2>&1; then
      echo "$candidate"
      return
    fi
  done
  echo "python3"
}

PYTHON="$(pick_python)"

if ! "$PYTHON" -c "import fastapi, sqlalchemy, uvicorn" >/dev/null 2>&1; then
  echo "QuizForge dependencies are missing for $PYTHON." >&2
  echo "Install them with:" >&2
  echo "  $PYTHON -m pip install -r requirements.txt" >&2
  echo "On Debian/Ubuntu you can also use: apt install python3-fastapi python3-sqlalchemy python3-uvicorn" >&2
  exit 1
fi

if ! "$PYTHON" -c "import pydantic; assert int(pydantic.VERSION.split('.')[0]) >= 2" >/dev/null 2>&1; then
  PYDANTIC_VERSION="$("$PYTHON" -c "import pydantic; print(pydantic.VERSION)" 2>/dev/null || echo unknown)"
  echo "QuizForge requires Pydantic 2.x (found $PYDANTIC_VERSION for $PYTHON)." >&2
  echo "Use the project virtualenv, e.g.:" >&2
  echo "  PYTHON=/root/.venv/bin/python ./run.sh" >&2
  echo "or install requirements with:" >&2
  echo "  $PYTHON -m pip install -r requirements.txt" >&2
  exit 1
fi

mkdir -p var/uploads var/backups

HOST="$(grep -E '^APP_HOST=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
PORT="$(grep -E '^APP_PORT=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
HOST="${HOST_OVERRIDE:-${HOST:-127.0.0.1}}"
PORT="${PORT_OVERRIDE:-${PORT:-8000}}"

echo "Starting QuizForge 2 with $PYTHON on http://${HOST}:${PORT}"
exec "$PYTHON" -m uvicorn app.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --proxy-headers \
  --forwarded-allow-ips "127.0.0.1" \
  --no-server-header
