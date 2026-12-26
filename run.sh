#!/usr/bin/env bash
# Start QuizForge 2 with Uvicorn.
#
#   ./run.sh                          # auto-detect a Python with dependencies
#   PYTHON=/usr/bin/python3 ./run.sh  # force a specific interpreter
#
set -euo pipefail

cd "$(dirname "$0")"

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
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"

echo "Starting QuizForge 2 with $PYTHON on http://${HOST}:${PORT}"
exec "$PYTHON" -m uvicorn app.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --proxy-headers \
  --forwarded-allow-ips "127.0.0.1" \
  --no-server-header
