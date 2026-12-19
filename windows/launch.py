"""Run via the private Python runtime with -I, never from user site-packages."""
import ctypes
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.coinit_flags=2
try:
    import app
    app.main()
except Exception as exc:
    ctypes.windll.user32.MessageBoxW(None,
        'GlidePilot could not start ('+type(exc).__name__+'). Extract the full folder and run Check Windows.cmd for details.',
        'GlidePilot',16)
    raise
