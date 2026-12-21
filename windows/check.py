"""Local checks. No input injection, recording, account access or network requests."""
from pathlib import Path
import sys
import threading
import tempfile
import os

root=Path(__file__).resolve().parent
sys.path.insert(0,str(root if (root/'app.py').exists() else root.parent/'GlidePilot'))
sys.coinit_flags=2
import host
host.startup()
import tkinter as tk
from unittest.mock import patch
import app, diagnostics, custom_instructions
from stream_panel import StreamPanel
from display_map import DesktopMap
from live_desktop import DesktopSource
from winpilot import input, access, settings, native
import sounddevice as sd
import sherpa_onnx

def check():
    driver=host.driver()
    scope=DesktopMap(driver.displays())
    assert scope.layout
    print('Display count',len(scope.layout))
    source=DesktopSource(driver,scope,None,True,lambda *_:None,threading.Event())
    assert source.session()['delegation']['responses']['tools'][0]['name']=='windows_control'
    assert access.client().GetRootControl()
    print('Desktop adapter and UI Automation OK')
    os.environ.pop('OPENAI_API_KEY',None)
    with tempfile.TemporaryDirectory() as temp, patch.object(settings,'read_key',return_value=''), \
         patch.object(diagnostics,'DIRECTORY',Path(temp)), patch.object(custom_instructions,'PREFERENCES',Path(temp)/'text.txt'), \
         patch('stream_panel.timer_preference',return_value=5):
        window=tk.Tk()
        window.withdraw()
        try:
            pilot=app.Pilot(window)
            pilot.open_stream()
            window.update()
            panel=pilot.stream
            window.deiconify()
            window.update()
            native.protect_window(window)
            assert panel and panel.stop is None and not panel.actions.get()
            panel.edit_preferences()
            panel.instructions.insert('1.0','Test words')
            panel.save_preferences()
            assert custom_instructions.load()=='Test words'
            print('Muted startup, key controls and instructions OK')
        finally:window.destroy()
    try:print('Microphone inputs available',sum(d['max_input_channels']>0 for d in sd.query_devices()))
    except sd.PortAudioError:print('No audio service')
    print('Offline checks complete. No API session started.')


if __name__=='__main__':check()
