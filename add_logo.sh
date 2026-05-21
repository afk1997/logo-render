#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: Python 3 was not found. Please install Python 3, then run this again." >&2
  exit 1
fi

exec python3 process_videos.py "$@"
