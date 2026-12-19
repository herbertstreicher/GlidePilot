# GlidePilot

**Windows 11 x64 preview** · [Download the portable app](https://github.com/herbertstreicher/GlidePilot/releases/tag/v0.11.3-windows-preview.1) · [Windows setup and test guide](windows/README.md) · [Building both platforms](windows/BUILD.md)

**Control your desktop by describing what you want to do.** GlidePilot is an experimental voice accessibility app for people who find a mouse, keyboard or trackpad difficult to use.

Imagine you have a note on your laptop and a folder on a second display. You say *“Find the Blue Kite note, open it, then move it into Flight Archive.”* GlidePilot can search for the file, bring the right window forward and move the document. You can speak again to change direction. There is no wake word or display picker.

[Download for Mac](https://github.com/herbertstreicher/GlidePilot/releases/latest) · [Run from source](#run-from-source) · [How it works](#how-it-works) · [Contribute](CONTRIBUTING.md) · [Report a barrier](https://github.com/herbertstreicher/GlidePilot/issues/new/choose) · [MIT license](LICENSE)

## Help make this usable

We want to hear from people who rely on voice or alternative input every day. Tell us one task you want to do, what got in the way and how you would know it worked. A short description in your own words is enough. No code or recordings required.

Good places to start include keyboard and VoiceOver access to **End & mute**, handling natural pauses without losing a task, and checking that an edit took effect across different display sizes. See [contribution ideas and test instructions](CONTRIBUTING.md).

## Build 44 in this checkout

Use **Settings → Custom instructions** while muted to save nicknames, preferred apps and other defaults. Your Mac stores them locally. Each Live session shares the full text with OpenAI, including in view-only mode. [How to edit or clear your instructions](GlidePilot/README.md#custom-instructions).

### Pointer and field checks from build 43

This version can check initial click targets against recent frames and a new capture. It can ask the active app to expose missing text controls. See the [control notes](GlidePilot/README.md#first-pointer-action-and-missing-fields-in-build-43).

### Ordered actions from build 42

GlidePilot can run an ordered group of visible clicks, window focus and keystrokes from one model request. It checks the target at each step and sends the final view back. Control stays interruptible. When the model needs to inspect new information, it can request another turn.

While muted, choose **Settings → Session length** for 5, 10 or 20 minutes, or No time limit. The timer estimates active video charges. Backend model and tool charges are separate. **Session → Live action model** offers GPT-6 Luna or GPT-6.1 Terra. See the [model and billing guide](GlidePilot/README.md#live-action-model). The build 40 download below predates these changes.

## Faster navigation in 0.11.3 build 40

For everyday movement, enable **Control my Mac** and choose **Session → Start Local Navigation**. This separate mode uses the on-device English speech weights included in the Mac download and needs no API key. Try “Open Safari”, “Page down”, “Next tab”, or “Keep scrolling”. Speak to interrupt a scrolling run. **End & mute** remains the immediate local stop.

Use **Start sharing** for open-ended work. Live can now group up to four navigation steps, use named Accessibility controls and request a bounded scroll run. Read the [navigation guide](GlidePilot/README.md#local-navigation) for permissions, supported commands, fallback behavior and timing measurements.

## Before you start

- **Live sessions cost money.** This version uses the OpenAI Live API and requires a project key with access to the configured model, `gpt-live-1.2`. A ChatGPT subscription alone does not enable this mode. The **Test API** button also makes a paid call.
- **Sharing includes every active display and microphone audio.** OpenAI may also receive visible control labels and states, close-ups, window geometry, matching filenames, paths and metadata. Close sensitive content on every screen first. View-only sharing still sends audio and video.
- **Mac control acts without per-step confirmation.** Nearby voices, misleading content and model mistakes can cause unintended actions, including typing in Terminal, sending messages or moving files to Trash. Try a disposable document first. Avoid sensitive tasks.
- **Plan how you will stop.** The app opens muted. Choose **End & mute** or press **Escape** with the GlidePilot panel focused. A spoken stop depends on network and model response. Ending a session cannot undo actions already taken. Sessions stop after five minutes by default. While muted, select **No time limit** in Settings to keep sharing until you stop or the service disconnects. This choice is saved. API charges continue while sharing. Spoken replies are off.

## Download the Mac app

1. Download **GlidePilot-0.11.3-build40-Apple-Silicon.zip** from [GitHub Releases](https://github.com/herbertstreicher/GlidePilot/releases/tag/v0.11.3-build40). Requires Apple Silicon and macOS 14 or later. No separate Python installation or build is needed.
2. Unzip the archive and move the entire GlidePilot folder to Applications. Open **GlidePilot.app**. The app is signed locally and has no Apple notarization. If macOS blocks the launch, review [Apple’s guidance](https://support.apple.com/en-us/102445). Only proceed if you trust the download.
3. For Live sessions, enter your own API key in **Settings**. To remember the key across launches, quit GlidePilot and open the optional **GlidePilot Start.app** in the same folder. See the [Keychain guide](launcher/Keychain.md).
4. Choose a microphone. Grant microphone and screen recording access for sharing. Mac control needs additional permission. Start with a blank document and keep **End & mute** within reach.

## Run from source

Use an Apple Silicon Mac running macOS 14 or later, Git and Python 3.12 with Tk. The steps below are for development. The Mac download includes its own Python runtime.

```sh
git clone https://github.com/herbertstreicher/GlidePilot.git
cd GlidePilot
python3.12 -c 'import tkinter'
GLIDEPILOT_PYTHON=python3.12 bash GlidePilot/Launch.command
```

The launcher creates a project virtual environment, installs dependencies and generates two synthetic audio samples locally using the macOS Samantha voice. The optional offline speech models are separate. Live control works without those weights.

1. Open **Settings** and enter your own API key for this session. The app also reads `OPENAI_API_KEY` if already set. Keep keys out of source files and bug reports.
2. Select the microphone. Leave **Control my Mac** off to try viewing first. Starting a session requires microphone and screen recording permissions. macOS may identify the host as Terminal or Python. Check the named process before granting access.
3. When ready, choose **Start sharing**. Try asking *“What windows are open?”* Then **End & mute**.
4. To try actions, enable **Control my Mac** and grant the requested macOS control permission. Open an empty TextEdit document. Try *“Type green apple in the blank note.”* Check the result, then end sharing.

For a free first check, run the [offline tests](CONTRIBUTING.md#run-the-offline-tests). The [app guide](GlidePilot/README.md) also covers diagnostics, local builds and older optional modes.

## How it works

| Part | Responsibility |
| --- | --- |
| [Stream panel](GlidePilot/stream_panel.py) and [Live connection](GlidePilot/live_api.py) | Capture audio and display frames, show captions and disconnect locally. |
| [Desktop session](GlidePilot/live_desktop.py) | Send the model fresh views and return each tool result. The model chooses the next step. |
| [Visual interaction](GlidePilot/visual_loop.py) and [display mapping](GlidePilot/display_map.py) | Convert points in the combined view or a close-up to Mac coordinates and check the target before input. |
| [Mac actions](GlidePilot/mac_actions.py) and [files](GlidePilot/file_service.py) | Operate windows, send input, launch apps and work with files the current user can access. |

Some controls can be covered or inaccessible. A focus change can cancel a click. A pause in speech can interrupt an unfinished action. A delivered click only confirms that macOS received input. Please check the outcome before repeating a request.

## Privacy and licensing

Read [security and privacy](SECURITY.md) before testing or reporting an issue. GlidePilot code is available under the [MIT license](LICENSE). The [third-party notices](THIRD_PARTY.md) describe the optional speech assets. GlidePilot is an independent project.
