"""Platform boundaries used by the shared panel, session and tool dispatcher."""
import os
from pathlib import Path
import sys

WINDOWS = sys.platform == 'win32'
DEVICE = 'PC' if WINDOWS else 'Mac'
CONTROL = 'Control my ' + DEVICE
DATA = (Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'GlidePilot'
        if WINDOWS else Path.home() / 'Library/Application Support/GlidePilot')
LOGS = DATA / 'Logs' if WINDOWS else Path.home() / 'Library/Logs/GlidePilot'


def driver():
    if WINDOWS:
        from winpilot.native import WindowsDesktop
        return WindowsDesktop()
    from desktop import MacDesktop
    return MacDesktop()


def startup():
    if WINDOWS:
        from winpilot.native import initialize
        initialize()


def microphone_name(info):
    if WINDOWS:
        import sounddevice as sd
        return info['name'] + ' · ' + sd.query_hostapis(info['hostapi'])['name']
    return info['name']


def shortcut(sequence):
    return sequence.replace('Command', 'Control') if WINDOWS else sequence


def say():
    if WINDOWS:
        return [sys.executable, '-I', str(Path(__file__).parent / 'winpilot' / 'speak.py')]
    return ['/usr/bin/say', '-r', '192', '-f', '-']
