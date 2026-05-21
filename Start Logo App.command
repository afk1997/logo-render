#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_DIR"

show_error() {
  local message="$1"
  /usr/bin/osascript - "$message" <<'APPLESCRIPT' >/dev/null
on run argv
  display alert "Could not start web app" message (item 1 of argv) as critical
end run
APPLESCRIPT
}

if ! command -v python3 >/dev/null 2>&1; then
  show_error "Python 3 was not found. Please install Python 3, then run this again."
  exit 1
fi

echo "Starting Arham Video Processor..."
echo "Chrome should open automatically."
echo "Keep this Terminal window open while the web UI is running."
echo

python3 web_logo_app.py
