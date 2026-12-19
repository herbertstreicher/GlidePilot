"""Verify extracted runtime, speech graphs and GUI on a disposable hosted desktop."""
from pathlib import Path
import sys
import os
import time
import subprocess
import ctypes

if os.getenv('RUNNER_ENVIRONMENT')!='github-hosted' or os.getenv('GITHUB_ACTIONS')!='true':
    raise SystemExit('Requires a disposable hosted runner.')
root=Path(sys.argv[1]).resolve()
exe=root/'python/python.exe'
subprocess.run([exe,'-I','-B',root/'app/check.py'],check=True,timeout=45)
subprocess.run([exe,'-I','-B','-c',
                "import sys;sys.path.insert(0,sys.argv[1]);from local_navigation import load_decoder; load_decoder()",
                root/'app'],check=True,timeout=90)
print('Bundled offline recognizer loaded.')
subprocess.run([root/'GlidePilot.exe'],cwd=root,timeout=15,check=True)
user=ctypes.windll.user32
for _ in range(100):
    hwnd=user.FindWindowW(None,'GlidePilot')
    if hwnd and user.IsWindowVisible(hwnd):
        time.sleep(1)
        assert user.IsWindowVisible(hwnd)
        user.PostMessageW(hwnd,0x10,0,0)
        print('Verified portable launcher and visible GlidePilot window.')
        break
    time.sleep(.2)
else:
    raise RuntimeError('Portable launcher did not open the home window')
