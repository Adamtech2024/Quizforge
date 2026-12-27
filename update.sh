#!/bin/sh
# QuizForge update helper — import an old installation or backup safely.
#
#   ./update.sh
#   ./update.sh --source /path/to/old-folder-or-backup --yes
#
# The current database is backed up before importing. Existing data is kept.
set -eu

cd "$(dirname "$0")"

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
      && "$candidate" -c "import dotenv, sqlalchemy, fastapi" >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  done
fi
if [ -z "$PYTHON" ]; then
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PYTHON="$candidate"
      break
    fi
  done
fi
if [ -z "$PYTHON" ]; then
  echo "QuizForge needs Python 3 to import old installations." >&2
  exit 1
fi
if ! "$PYTHON" -c "import dotenv, sqlalchemy, fastapi" >/dev/null 2>&1; then
  echo "QuizForge dependencies are missing for $PYTHON." >&2
  echo "Install them first with:" >&2
  echo "  $PYTHON -m pip install -r requirements.txt" >&2
  exit 1
fi

if [ ! -f app/accounts/migration.py ]; then
  echo "QuizForge migration module not found: app/accounts/migration.py" >&2
  echo "This checkout is missing the reorganized app/accounts folder." >&2
  echo "Pull the latest code (git pull) or copy the new app/accounts/ folder here, then run this script again." >&2
  exit 1
fi

# Make sure the project root is importable even if PYTHONPATH is customized.
PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH

exec "$PYTHON" -m app.accounts.migration import "$@"
