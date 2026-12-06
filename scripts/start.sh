#!/bin/sh
# The first command of every edit, on Windows (Git Bash) and Mac. Before setup there is no private
# Python (.venv) to run start.py with, so say that calmly instead of ending in an error.
# Usage: bash scripts/start.sh [video] [--status] [--as-new]     (everything goes on to start.py)
cd "$(dirname "$0")/.." || exit 1
for py in .venv/Scripts/python.exe .venv/bin/python; do
  [ -x "$py" ] && exec "$py" scripts/start.py "$@"
done
echo "Step: setup is not finished."
echo "Next: /ayo-setup"
