#!/bin/bash
# Ayo on Code Video Editor: Mac check and setup. Works with the bash that comes with macOS.
#
#   bash scripts/doctor.sh             check only
#   bash scripts/doctor.sh --install   check and install what is missing (after the user said yes)
#   bash scripts/doctor.sh --effects   add the effects parts, about 50 MB (after the user said yes)
#
# Installs: Python 3.11 and FFmpeg with Homebrew, the Python parts into the .venv folder
# inside this project, and the speech model into ~/Library/Caches/ayo-on-code-editor/models.

cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
INSTALL=0
[ "$1" = "--install" ] && INSTALL=1
EFFECTS=0
[ "$1" = "--effects" ] && EFFECTS=1

# Files from a downloaded zip carry a "from the internet" mark. Remove it inside this folder only.
xattr -dr com.apple.quarantine "$ROOT" 2>/dev/null

if [ "$(uname -s)" != "Darwin" ]; then
  echo "This script is for Macs. On Windows, use scripts\\doctor.ps1."
  exit 1
fi
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != "1" ]; then
  echo "Problem: this is an Intel Mac. Version 1 of the editor needs an Apple Silicon Mac (M1 or newer)."
  exit 1
fi

test_python() {
  [ -x "$1" ] || return 1
  "$1" -c "import sys,struct,platform;v=sys.version_info[:2];sys.exit(0 if (3,11)<=v<=(3,13) and struct.calcsize('P')==8 and platform.machine()=='arm64' else 1)" 2>/dev/null
}

find_python() {
  local first="$ROOT/.venv/bin/python"
  if [ -f "$ROOT/.venv/ayo-root.txt" ] && [ "$(cat "$ROOT/.venv/ayo-root.txt")" != "$ROOT" ]; then first=""; fi
  for p in "${first:-/nonexistent}" /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.13 \
           /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
           "$(command -v python3.11)" "$(command -v python3.12)" "$(command -v python3)"; do
    if test_python "$p"; then echo "$p"; return 0; fi
  done
  return 1
}

find_ffmpeg() {
  for p in "$(command -v ffmpeg)" /opt/homebrew/bin/ffmpeg /usr/local/bin/ffmpeg; do
    if [ -n "$p" ] && [ -x "$p" ]; then echo "$p"; return 0; fi
  done
  return 1
}

PY="$(find_python)"
FF="$(find_ffmpeg)"
# Homebrew by its full path, so the "Next steps" text at the end of its install can be ignored.
BREW=""
for b in /opt/homebrew/bin/brew /usr/local/bin/brew "$(command -v brew)"; do
  if [ -n "$b" ] && [ -x "$b" ]; then BREW="$b"; break; fi
done

venv_moved() {
  [ -f "$ROOT/.venv/ayo-root.txt" ] && [ "$(cat "$ROOT/.venv/ayo-root.txt")" != "$ROOT" ]
}

homebrew_steps() {
  cat <<'STEPS'
This Mac needs Homebrew first. Homebrew is a free, well-known installer for Mac tools.
It asks for your Mac password, so you need to do this part yourself, once. About 5 minutes.

1. Press Command + Space, type Terminal, and press Enter. A window with text opens.
2. Copy this whole line (it comes from the official site, brew.sh), paste it into Terminal, and press Enter:

/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

3. When it asks for your password, type your Mac password and press Enter.
   No letters or dots show while you type. That is normal.
4. If it says "Press RETURN to continue", press Enter.
5. Apple may open a popup to install "command line developer tools". Click Install.
   This can take 10 to 30 minutes and uses about 1 GB of data. Let it finish.
6. At the end, Homebrew shows "Next steps" with more commands. You can skip them.
   The editor finds Homebrew by itself.
7. Close Terminal. Come back here and type: continue
STEPS
}

if [ $INSTALL = 1 ]; then
  if { [ -z "$PY" ] || [ -z "$FF" ]; } && [ -z "$BREW" ]; then
    homebrew_steps
    exit 1
  fi
  if [ -z "$PY" ]; then
    echo "Installing Python 3.11 (about 60 MB)."
    "$BREW" install python@3.11 >/dev/null 2>&1
    PY="$(find_python)"
    [ -z "$PY" ] && { echo "Problem: Python did not install. Close Claude, open it again, and say \"set me up\" again."; exit 1; }
    echo "Python is installed."
  fi
  if [ -z "$FF" ]; then
    echo "Installing FFmpeg (about 200 MB with its parts). This can take a while."
    "$BREW" install ffmpeg >/dev/null 2>&1
    FF="$(find_ffmpeg)"
    [ -z "$FF" ] && { echo "Problem: FFmpeg did not install. Close Claude, open it again, and say \"set me up\" again."; exit 1; }
    echo "FFmpeg is installed."
  fi
  if venv_moved; then
    echo "This folder was moved or renamed. Rebuilding the private Python folder (.venv)."
    rm -rf "$ROOT/.venv"
    PY="$(find_python)"
  fi
  if [ ! -x "$ROOT/.venv/bin/python" ]; then
    echo "Making a private Python folder for the editor (.venv)."
    "$PY" -m venv "$ROOT/.venv" || { echo "Problem: could not make the .venv folder. Is the disk full?"; exit 1; }
  fi
  mkdir -p "$ROOT/work"
  echo "Installing the Python parts (about 80 MB). This can take a few minutes."
  if ! "$ROOT/.venv/bin/python" -m pip install --disable-pip-version-check --no-input -q -r "$ROOT/requirements.txt" > "$ROOT/work/pip-install.log" 2>&1; then
    echo "Problem: the Python parts did not install. Check the internet and say \"set me up\" again. Details: work/pip-install.log"
    exit 1
  fi
  echo "Python parts installed."
  echo "$ROOT" > "$ROOT/.venv/ayo-root.txt"
  PY="$ROOT/.venv/bin/python"
  "$PY" "$ROOT/scripts/doctor.py" --download-model || exit 1
fi

if [ $EFFECTS = 1 ]; then
  if [ ! -x "$ROOT/.venv/bin/python" ]; then echo "Problem: set up the editor first, then add effects."; exit 1; fi
  mkdir -p "$ROOT/work"
  echo "Adding the effects parts (about 50 MB to download). This can take a few minutes."
  if ! "$ROOT/.venv/bin/python" -m pip install --disable-pip-version-check --no-input -q -r "$ROOT/requirements-effects.txt" > "$ROOT/work/pip-effects.log" 2>&1; then
    echo "Problem: the effects parts did not install. Check the internet and try again. Details: work/pip-effects.log"
    exit 1
  fi
  echo "Effects parts installed."
  PY="$ROOT/.venv/bin/python"
fi

if [ -z "$PY" ]; then
  echo "Python 3.11 is not installed yet. Setup can install it (about 60 MB)."
  [ -z "$FF" ] && echo "FFmpeg is not installed yet either (about 200 MB)."
  # A check that finds things to set up has worked, so it is not an error.
  exit $INSTALL
fi

AFTER=""
[ $INSTALL = 1 ] && AFTER="--after-install"
if [ -n "$FF" ]; then
  "$PY" "$ROOT/scripts/doctor.py" --python "$PY" --ffmpeg "$FF" $AFTER
else
  "$PY" "$ROOT/scripts/doctor.py" --python "$PY" $AFTER
fi
exit $?
