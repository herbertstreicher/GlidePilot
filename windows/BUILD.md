# Maintaining GlidePilot on macOS and Windows

Keep changes to the panel, audio stream, model settings, interruption handling, file references, tool validation and action sequencing in `GlidePilot/`. The session calls the platform factory in `host.py`. Mac uses the existing Quartz, ScreenCaptureKit and Accessibility implementation. Windows supplies the implementations in `winpilot/`. Only Windows translates the four tool names and built-in descriptions. User instructions and text payloads go through unchanged.

## Develop on Windows

Use 64-bit CPython 3.12 with Tcl/Tk. From the repository root in PowerShell run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r windows\requirements.lock
.\.venv\Scripts\python.exe windows\check.py
.\.venv\Scripts\python.exe GlidePilot\app.py
```

This runs Live without offline speech weights. For local speech, add the four verified weights described in [the notices](../THIRD_PARTY.md). They also ship in the preview ZIP under `app/speech_model`. The Mac source launcher and build commands are unchanged. Keep both adapters covered when changing tool inputs. Run `python -m unittest discover -s tests` from the GlidePilot directory on Mac. The Windows workflow runs the Windows contract and timer tests and isolated desktop tests on disposable hosted runners. The hosted image uses Windows Server and one virtual display. Test a headset, two monitors with different scales, pointer drags, display unplugging and cancellation on Windows 11 before promoting a stable release.

## Assemble the portable distribution

Use a fresh staging folder, 64-bit Python 3.12 and Zig 0.13.0. `python windows/package.py WORK --zig PATH_TO_ZIG` downloads the Windows runtime, checks its hash, stages locked Windows wheels in WORK/libs and compiles the launcher. Use `python windows/package.py WORK --prepared --weights WEIGHTS --notices NOTICES --media MEDIA` to combine those files into the ZIP. Use a fresh staging folder for each build. Before bundling, `WORK/stage` must contain only `python` and `GlidePilot.exe`. Keep the model weights and notices in separate clean directories. The package check rejects links and known private filenames. Review every archive before distributing it. WEIGHTS must match speech-model.sha256. NOTICES and MEDIA are the Notices and Notices/Media-Sources folders in the previous preview or the corresponding build materials for the pinned libraries. When changing runtime dependencies, update requirements.lock and the matching notices and source archives together. Never add credentials, profiles or user storage to the staging folder.

The launcher runs only the included Python interpreter in isolated mode. It does not need a system Python installation. The preview is unsigned. Test an extracted copy in a path with spaces before publishing.
