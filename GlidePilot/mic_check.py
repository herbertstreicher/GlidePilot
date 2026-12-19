"""Short, isolated microphone diagnostic. No audio files or transcripts."""
import queue
import subprocess
import tempfile
import time
from pathlib import Path
from speech import Microphone
from desktop_check import tick

def run():
    from AppKit import NSApplication
    NSApplication.sharedApplication()
    folder=Path(tempfile.mkdtemp(prefix="gp-mic-"))
    def log(message):
        with (folder/"results.txt").open("a") as f: print(message,file=f)
    mic=Microphone()
    speaker=None
    try:
        log("Requesting microphone permission for GlidePilot 0.11.2")
        mic.request()
        deadline=time.monotonic()+120
        start=None
        warnings=0
        heard=False
        while time.monotonic()<deadline:
            tick()
            while True:
                try: kind,value,revision=mic.events.get_nowait()
                except queue.Empty: break
                if kind=="permission":
                    if not value: raise RuntimeError("Microphone access denied.")
                    log("Microphone authorized")
                    mic.start()
                if kind=="error": raise RuntimeError(value)
                if kind=="ready":
                    start=time.monotonic()
                    deadline=start+18
                    log(f"Capturing locally at {mic.rate} Hz. No commands will be executed.")
                if kind=="gap": warnings+=1
                if kind=="final" and speaker and value=="status": heard=True
            if start and not speaker and time.monotonic()-start>=12:
                log(f"12 second idle check. Blocks {mic.blocks}, overflows {mic.gaps}, queue drops {mic.dropped}, warnings {warnings}")
                speaker=subprocess.Popen(["/usr/bin/say","-v","Samantha","status"])
        if start is None or mic.samples<mic.rate*14: raise RuntimeError("Insufficient audio received.")
        log(f"18 second check. Blocks {mic.blocks}, overflows {mic.gaps}, queue drops {mic.dropped}, warnings {warnings}")
        log(f"Speaker to microphone status recognized {heard}")
    except Exception as e: log("Stopped. "+str(e)[:180])
    finally:
        if speaker and speaker.poll() is None: speaker.terminate()
        mic.close()
        if mic.thread: mic.thread.join(3)
        log("Microphone closed." if not mic.thread or not mic.thread.is_alive() else "Closing microphone.")
