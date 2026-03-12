#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd)"
# Ensure BRAVE_API_KEY is loaded from secrets if not already in env
if [ -f "$SCRIPT_DIR/../secrets/local.env" ]; then
  set +u
  set -a
  source "$SCRIPT_DIR/../secrets/local.env"
  set +a
  set -u
fi
# Run the Python search script
python3 "$SCRIPT_DIR/brave_search.py" "$1" --limit 5
