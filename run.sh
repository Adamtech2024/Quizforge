#!/bin/sh
# Start QuizForge 2 with Uvicorn, plus Pocket TTS voice server when available.
#
#   ./run.sh                          # auto-detect Python; app on APP_PORT (8000),
#                                     #   Pocket TTS started on the next port (8001)
#   ./run.sh --port 3001              # dev pkg: app 3001, Pocket TTS 3002 (-p too)
#   ./run.sh --host 0.0.0.0           # override APP_HOST from .env (-H works too);
#                                     #   0.0.0.0 = reachable from LAN devices + tunnel
#   POCKET_TTS_URL=off ./run.sh       # don't start Pocket TTS; read-aloud disabled
#   POCKET_TTS_BIN=/path/to/binary ./run.sh   # use a specific Pocket TTS binary
#   PYTHON=/usr/bin/python3 ./run.sh  # force a specific interpreter
#
# Pocket TTS (https://github.com/kyutai-labs/pocket-tts) runs on CPU. Install
# the CPU-only PyTorch build (avoids the ~3GB CUDA wheels on Linux):
#   python3 -m pip install pocket-tts "tokenizers<1" --extra-index-url https://download.pytorch.org/whl/cpu
# ("tokenizers<1" avoids the tokenizers 1.x API break that removes
# Tokenizer.get_vocab_size and stops pocket-tts from loading its model.)
# Without installing it, run.sh can use uvx with the same CPU index:
#   uvx --with "tokenizers<1" --index https://download.pytorch.org/whl/cpu pocket-tts serve
#
# run.sh auto-starts Pocket TTS when POCKET_TTS_URL is blank (auto pair) and a
# `pocket-tts` command, Python module, uvx/uv, or POCKET_TTS_BIN is available.
# Set POCKET_TTS_URL to a URL to use an external server instead. Pocket TTS
# is the only voice engine; read-aloud is unavailable when it is not running.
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

mkdir -p data/database data/uploads data/backups data/logs

HOST="$(grep -E '^APP_HOST=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
PORT="$(grep -E '^APP_PORT=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
HOST="${HOST_OVERRIDE:-${HOST:-127.0.0.1}}"
PORT="${PORT_OVERRIDE:-${PORT:-8000}}"

# Keep app.config (and the paired Pocket TTS port) in sync with --port overrides.
APP_PORT="$PORT"
export APP_PORT

# ── Pocket TTS (optional server voices on app port + 1) ──────
TTS_PORT=$((PORT + 1))
TTS_PID=""
APP_PID=""
TTS_LOG="data/logs/pocket-tts.log"
TTS_CPU_INDEX="https://download.pytorch.org/whl/cpu"

cleanup() {
  for pid in "$TTS_PID" "$APP_PID"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
  done
  for pid in "$TTS_PID" "$APP_PID"; do
    if [ -n "$pid" ]; then
      wait "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT
# mksh (Android /system/bin/sh) skips the EXIT trap when a signal trap exits
# under `set -e`, so run cleanup explicitly before exiting on signals.
trap 'cleanup; trap - EXIT; exit 130' INT
trap 'cleanup; trap - EXIT; exit 143' TERM

port_open() {
  "$PYTHON" - "$1" <<'PY' 2>/dev/null
import socket, sys
s = socket.socket()
s.settimeout(0.3)
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
s.close()
PY
}

# POCKET_TTS_URL: environment wins, then .env, then blank (= start local Pocket TTS).
POCKET_TTS_VALUE="${POCKET_TTS_URL-}"
if [ -z "${POCKET_TTS_URL+x}" ]; then
  POCKET_TTS_VALUE="$(grep -E '^POCKET_TTS_URL=' .env 2>/dev/null | tail -1 | cut -d= -f2- || true)"
fi
POCKET_TTS_LOWER="$(printf '%s' "$POCKET_TTS_VALUE" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"

start_tts() {
  mkdir -p data/logs
  : > "$TTS_LOG"
  "$@" serve --host 127.0.0.1 --port "$TTS_PORT" >>"$TTS_LOG" 2>&1 &
  TTS_PID=$!
}

ensure_pocket_tts_tokenizers() {
  # pocket-tts 4.x calls Tokenizer.get_vocab_size(), which tokenizers 1.x
  # removed. If an existing venv has tokenizers 1.x, install a compatible
  # 0.x build before starting the server.
  if ! "$PYTHON" -c "import tokenizers" >/dev/null 2>&1; then
    return 0
  fi
  if "$PYTHON" -c "import tokenizers; raise SystemExit(0 if hasattr(tokenizers.Tokenizer, 'get_vocab_size') else 1)" >/dev/null 2>&1; then
    return 0
  fi
  TTS_TOK_VERSION="$("$PYTHON" -c "import tokenizers; print(getattr(tokenizers, '__version__', 'unknown'))" 2>/dev/null || echo unknown)"
  echo "Pocket TTS dependency mismatch: tokenizers $TTS_TOK_VERSION removed Tokenizer.get_vocab_size."
  echo "Installing compatible tokenizers (<1) into $PYTHON ..."
  if "$PYTHON" -m pip install --quiet "tokenizers<1"; then
    echo "tokenizers compatibility fix installed."
  else
    echo "warning: could not install tokenizers<1 automatically." >&2
    echo "Run: $PYTHON -m pip install 'tokenizers<1'" >&2
  fi
}

if [ -n "$POCKET_TTS_LOWER" ]; then
  export POCKET_TTS_URL="$POCKET_TTS_VALUE"
  case "$POCKET_TTS_LOWER" in
    off|none|disabled|0|false)
      echo "Pocket TTS disabled (POCKET_TTS_URL=$POCKET_TTS_VALUE) — read-aloud unavailable"
      ;;
    *)
      echo "Using external Pocket TTS at $POCKET_TTS_VALUE (not started by run.sh)"
      ;;
  esac
else
  POCKET_TTS_URL="http://127.0.0.1:${TTS_PORT}"
  export POCKET_TTS_URL
  TTS_BIN="${POCKET_TTS_BIN-}"
  if port_open "$TTS_PORT"; then
    echo "Pocket TTS port $TTS_PORT already in use — using the service listening there"
  else
    ensure_pocket_tts_tokenizers
    if [ -n "$TTS_BIN" ] && { [ -x "$TTS_BIN" ] || command -v "$TTS_BIN" >/dev/null 2>&1; }; then
      start_tts "$TTS_BIN"
    elif [ -x "./.venv/bin/pocket-tts" ]; then
      start_tts "./.venv/bin/pocket-tts"
    elif [ -x "$HOME/.local/bin/pocket-tts" ]; then
      start_tts "$HOME/.local/bin/pocket-tts"
    elif command -v pocket-tts >/dev/null 2>&1; then
      start_tts pocket-tts
    elif "$PYTHON" -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('pocket_tts') else 1)" >/dev/null 2>&1; then
      start_tts "$PYTHON" -m pocket_tts
    elif [ "$(uname -o 2>/dev/null || true)" = "Android" ] || [ -n "${TERMUX_VERSION-}" ]; then
      echo "Pocket TTS not installed for $PYTHON — read-aloud unavailable."
      echo "On Linux/macOS/Windows install the CPU build with:"
      echo "  $PYTHON -m pip install pocket-tts 'tokenizers<1' --extra-index-url $TTS_CPU_INDEX"
      echo "On Android/Termux, use a supported PyTorch build or set POCKET_TTS_BIN / POCKET_TTS_URL."
    elif command -v uvx >/dev/null 2>&1; then
      # Always pin the CPU PyTorch index; plain PyPI pulls multi-GB CUDA wheels on Linux.
      start_tts uvx --with "tokenizers<1" --index "$TTS_CPU_INDEX" pocket-tts
    elif command -v uv >/dev/null 2>&1; then
      start_tts uv tool run --with "tokenizers<1" --index "$TTS_CPU_INDEX" pocket-tts
    else
      echo "Pocket TTS not found — read-aloud unavailable."
      echo "Install the CPU build with:"
      echo "  $PYTHON -m pip install pocket-tts 'tokenizers<1' --extra-index-url $TTS_CPU_INDEX"
      echo "or install uv / set POCKET_TTS_BIN or POCKET_TTS_URL."
    fi
  fi
  if [ -n "$TTS_PID" ]; then
    echo "Starting Pocket TTS on http://127.0.0.1:$TTS_PORT (log: $TTS_LOG)"
    sleep 1
    if ! kill -0 "$TTS_PID" 2>/dev/null; then
      echo "warning: Pocket TTS exited during startup — see $TTS_LOG (read-aloud unavailable)" >&2
      if grep -q "get_vocab_size" "$TTS_LOG" 2>/dev/null; then
        echo "hint: tokenizers 1.x is incompatible with pocket-tts; run: $PYTHON -m pip install 'tokenizers<1'" >&2
      fi
      wait "$TTS_PID" 2>/dev/null || true
      TTS_PID=""
    fi
  fi
fi

echo "Starting QuizForge 2 with $PYTHON on http://${HOST}:${PORT}"
"$PYTHON" -m uvicorn app.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --proxy-headers \
  --forwarded-allow-ips "127.0.0.1" \
  --no-server-header &
APP_PID=$!
wait "$APP_PID"
