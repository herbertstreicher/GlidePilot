#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "$(uname -s)" != Darwin ]]; then
  echo "GlidePilot live desktop mode requires macOS. Demo mode can also run on Linux with Tk and Pillow."
fi
PYTHON="${GLIDEPILOT_PYTHON:-python3}"
if ! "$PYTHON" -c 'import sys,tkinter; assert sys.version_info >= (3,10)' >/dev/null 2>&1; then
  echo "You need Python 3.10+ with Tk. Install Python from https://www.python.org/downloads/macos/ or install python and the corresponding python-tk package with Homebrew."
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  "$PYTHON" -m venv .venv
fi
if [[ ! -e .venv/.glidepilot-ready ]] || [[ requirements.txt -nt .venv/.glidepilot-ready ]]; then
  .venv/bin/python -m pip install -r requirements.txt
  touch .venv/.glidepilot-ready
fi
if [[ "$(uname -s)" == Darwin ]]; then
  .venv/bin/python tests/make_fixtures.py || echo "Sample audio unavailable. Test API requires the macOS Samantha voice. Live sharing can still run." >&2
fi
exec .venv/bin/python app.py
