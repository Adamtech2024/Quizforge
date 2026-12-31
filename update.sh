#!/bin/sh
# QuizForge update helper.
#
#   ./update.sh                              update code from the current Git remote
#   ./update.sh --source PATH [--yes ...]    import an old installation or backup
#
# GitHub update mode (no arguments):
#   * pulls the latest code from the repository's configured Git remote (origin)
#   * NEVER touches .env, data/ (database, accounts, uploads, backups, logs),
#     or any other untracked/ignored file
#   * saves any uncommitted edits to tracked files in a Git stash first
#     (never discards them); .env and data/ are untracked and stay untouched
#   * backs up the SQLite database first (into data/backups/)
#   * leaves logged-in sessions valid because sessions live in the preserved
#     database (no account is removed, no one is signed out)
set -eu

cd "$(dirname "$0")"

IMPORT_MODE=0
for arg in "$@"; do
  case "$arg" in
    --source|--source=*) IMPORT_MODE=1 ;;
  esac
done

if [ "$IMPORT_MODE" = "1" ]; then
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
fi

# ── Update code from the current Git remote (GitHub) ─────────────
if ! command -v git >/dev/null 2>&1; then
  echo "QuizForge update needs git, but git was not found." >&2
  exit 1
fi
if [ ! -d .git ]; then
  echo "This folder is not a Git checkout, so it cannot update itself." >&2
  echo "Clone the GitHub repository again and copy your .env and data/ folder across." >&2
  exit 1
fi

REMOTE="${QUIZFORGE_REMOTE:-origin}"
if ! git remote get-url "$REMOTE" >/dev/null 2>&1; then
  FALLBACK_URL="${QUIZFORGE_REPO_URL:-https://github.com/Adamtech2024/Quizforge.git}"
  echo "No '$REMOTE' remote found; adding it pointing at $FALLBACK_URL"
  git remote add "$REMOTE" "$FALLBACK_URL"
fi

STASH_NEEDED=0
if ! git diff --quiet || ! git diff --cached --quiet; then
  STASH_NEEDED=1
fi

# Keep a copy of the database before updating the code (non-destructive).
if [ -f data/database/quizforge.db ]; then
  mkdir -p data/backups
  STAMP="$(date +%Y%m%d-%H%M%S)"
  cp -p data/database/quizforge.db "data/backups/pre-update-$STAMP.db" 2>/dev/null || true
  echo "Database backed up to data/backups/pre-update-$STAMP.db"
fi

# Local edits to tracked code files are saved in a Git stash (never discarded,
# and .env/data/ are untracked so they stay in place untouched).
STASH_NAME=""
if [ "$STASH_NEEDED" = "1" ]; then
  STASH_NAME="quizforge-pre-update-$(date +%Y%m%d-%H%M%S)"
  echo "Saving your uncommitted code changes to a Git stash ($STASH_NAME)..."
  if ! git stash push -m "$STASH_NAME" >/dev/null; then
    echo "Could not save local changes; nothing was changed." >&2
    exit 1
  fi
fi

BRANCH="$(git symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
echo "Fetching latest code from $(git remote get-url "$REMOTE")..."
git fetch "$REMOTE" --prune
if [ -z "$BRANCH" ]; then
  if git rev-parse --verify --quiet "refs/remotes/$REMOTE/main" >/dev/null; then
    BRANCH="main"
  elif git rev-parse --verify --quiet "refs/remotes/$REMOTE/master" >/dev/null; then
    BRANCH="master"
  else
    echo "Could not determine a branch on '$REMOTE' to update from." >&2
    exit 1
  fi
fi
echo "Updating branch '$BRANCH' (fast-forward only)..."
if ! git pull --ff-only "$REMOTE" "$BRANCH"; then
  if [ -n "$STASH_NAME" ]; then
    if git stash pop >/dev/null 2>&1; then
      echo "Restored your local code edits." >&2
    else
      echo "Your local code edits are still saved in Git stash '$STASH_NAME'." >&2
    fi
  fi
  echo "Update aborted: your branch has diverged from $REMOTE/$BRANCH." >&2
  echo "Nothing sensitive was changed: .env, data/ and your accounts are untouched." >&2
  exit 1
fi

echo
echo "QuizForge is now at $(git rev-parse --short HEAD) on '$BRANCH'."
if [ -n "$STASH_NAME" ]; then
  echo "Your previous local code edits are saved in Git stash '$STASH_NAME'."
  echo "Restore them later with: git stash list && git stash pop"
fi
echo "Your .env, data/, accounts and active login sessions were NOT touched."
echo "Restart QuizForge with ./run.sh to use the new version."
