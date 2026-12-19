# Contributing to GlidePilot

People who use assistive technology are especially welcome. A description of a frustrating interaction can be as useful as a patch.

## Tell us about one task

[Open an issue](https://github.com/herbertstreicher/GlidePilot/issues/new/choose) in whatever format works for you. Dictation is fine. A useful example is “I paused halfway through naming a file and the first part ran on its own. I expected it to wait for the folder name.” Replace private details with fictional ones. Skip screenshots, full logs and API keys.

## Places to help

- **Accessible controls** — Check whether you can find, activate and confirm **End & mute** using VoiceOver, keyboard navigation or Switch Control. Report the first point where help was needed.
- **Speech interruptions** — Reproduce a pause within one sentence and a deliberate interruption with synthetic transcript events in `tests/test_interruption.py`. Check both cancellation and late tool results.
- **Visual feedback** — Use fake windows at different scales in `tests/test_visual_loop.py`. Check a change inside a control and an unrelated change elsewhere. Include a case with unchanged pixels.
- **File operations** — Reproduce an expired file reference using a temporary directory in `tests/test_files.py`. Check that the wrong file is never opened or moved.

## Run the offline tests

Start in the repository root on macOS with Python 3.12, Tk and the Samantha system voice. No account, API key or desktop permissions are needed for the unit suite.

```sh
cd GlidePilot
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tests/make_fixtures.py
python -m unittest discover -s tests
```

The tests use local fixtures, temporary files and loopback connections. To check the GUI from a graphical login or replay a file operation, run these in the same environment.

```sh
python tests/gui_smoke.py
PYTHONPATH=. python ../case.py
PYTHONPATH=. python tests/download_replay.py
```

The last replay simulates a 40-second download. Tests that control other apps, access a microphone or call an external service are separate and opt-in. Use only disposable test data. Never run untrusted changes with a real key or desktop control.

## Send a change

Fork the repository and make a branch from `main`. Keep each pull request focused on a single user-visible outcome. Include the steps you tested, the result and any limits. A draft is welcome. Use synthetic examples and keep any real desktop content local.

Let the Live model choose actions from the request and screen. Prefer general improvements to focus, coordinates, input delivery and feedback over hard-coded commands for one app. Keep local cancellation available and test what happens when control is disabled or a window changes.

## Building a Mac bundle

See the [build instructions](GlidePilot/README.md#rebuild-the-apple-silicon-app). Generate the two fixtures first. The optional [Keychain launcher](launcher/Keychain.md) pins a specific local build by its code signature. A fresh build needs its own verified pin. The source launcher works independently. `reuse.sh` is only for developers with an existing local bundle.

By contributing original work you agree to release it under the project's MIT license. Preserve notices for third-party material.
