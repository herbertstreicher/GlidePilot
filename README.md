# GlidePilot

| Platform | Source in this checkout | Download |
| --- | --- | --- |
| Apple Silicon, macOS 14+ | [0.11.3 build 75](GlidePilot/README.md) · [Run from source](#run-from-source) | [Build 75 ZIP](https://github.com/herbertstreicher/GlidePilot/releases/download/v0.11.3-build75/GlidePilot-0.11.3-build75-Apple-Silicon.zip) · [Install](#download-the-mac-app) |
| Windows 11 x64 | [Windows preview, build 44](windows/README.md) · [Build and test](windows/BUILD.md) | [Preview 2](https://github.com/herbertstreicher/GlidePilot/releases/tag/v0.11.3-windows-preview.2) |

The Mac download includes Demo mode, recording, project and task memory, and conversation search. The Windows source shares changes made since the Preview 2 archive. [Windows checks for the build 75 source](https://github.com/herbertstreicher/GlidePilot/actions/runs/51406230293) passed.

**Control your desktop by describing what you want to do.** GlidePilot is an experimental voice accessibility app for people who find a mouse, keyboard or trackpad difficult to use.

Imagine you have a note on your laptop and a folder on a second display. You say *“Find the Blue Kite note, open it, then move it into Flight Archive.”* GlidePilot can search for the file, bring the right window forward and move the document. You can speak again to change direction. There is no wake word or display picker.

[How it works](#how-it-works) · [Contribute](CONTRIBUTING.md) · [Report a barrier](https://github.com/herbertstreicher/GlidePilot/issues/new/choose) · [MIT license](LICENSE)

## Help make this usable

We want to hear from people who rely on voice or alternative input every day. Tell us one task you want to do, what got in the way and how you would know it worked. A short description in your own words is enough. No code or recordings required.

Good places to start include keyboard and VoiceOver access to **End & mute**, handling natural pauses without losing a task, and checking that an edit took effect across different display sizes. See [contribution ideas and test instructions](CONTRIBUTING.md).

## Mac build 75 in this checkout

Build 75 keeps protected Auto tasks on their current model across blockers and credential handoffs, releases temporary upgrades after recovery, and gives longer MCP drafts more time to finish. The [local MCP server](GlidePilot/README.md#local-mcp-server-for-mac) works with Codex and other agents. Open **Session → MCP Server** to pair one agent with the muted Mac app.

Build 71 lets Auto return to Terra after routine navigation or a completed credential handoff. It checks unchanged close-ups locally and flags costly worker starts. Manual selection, pending result checks and window-level Codex focus checks remain available.

Build 69 can type and advance with Tab after checking the field, and can return a closer view with a navigation action. It shortens unchanged window lists and avoids some duplicate images during read-only checks.

GlidePilot can focus a Codex window, verify the named conversation and draft in one call. A separate action handles sending. Auto keeps title corrections on the current model. A clear, arithmetic expression and submit sequence in Apple Calculator uses its keypad.

[Auto](GlidePilot/README.md#live-action-model) selects an action model locally as you speak. For recovery, Auto can keep routine corrections on Terra and step through Sol before Astra. You can also keep one model for the whole session. An optional estimated $2 alert is available under **Session**.

[Project memory](GlidePilot/README.md#project-memory) remembers ongoing work, decisions and blockers across Live sessions. Turn on **Remember recent tasks** and open **Settings → Memory → Projects**. Automatic updates can be paused independently. Live shares selected project notes with OpenAI.

Use [Demo mode](GlidePilot/README.md#demo-mode) to show a compact GlidePilot panel on the built-in display while recording. A local rehearsal is available without starting Live.

When a delegated desktop request gets no tool call or answer, GlidePilot asks Live to reassess it once and displays a warning if the wait continues. Long plan notes are shortened locally. [Recovery and memory limits](GlidePilot/README.md#temporary-microphone-mute-and-goal-continuity).

In **Settings → Memory**, keep short plans across launches and optionally search previous conversations. With search enabled, relevant speech from retained local logs can be shared with OpenAI during Live control. [How conversation search works](GlidePilot/README.md#search-past-conversations).

Use **Mute mic** during a session to temporarily silence microphone input. Sharing, recording, replies and Live charges continue. Use **End & mute** to disconnect. Live control can track a short goal summary across interruptions and check for conflicting stop replies. [Microphone and goal controls](GlidePilot/README.md#temporary-microphone-mute-and-goal-continuity).

Use **Session → Test Codex typing…** while muted to verify an unsent draft in an empty Codex message box. This test runs locally without an API call. [Codex typing and safeguards](GlidePilot/README.md#mac-chat-and-local-diagnostics).

[Local recording](GlidePilot/README.md#local-window-and-display-recording) saves one confirmed window or one entire selected display as a local, silent MP4. Controls return after recording and can be recalled from the Dock or Session menu. Codex can insert at a verified empty caret for ambiguous suggestions. By default, replacing an existing draft requires visible approval. **Session → Let the model edit and send chats directly** allows unprompted replacement, typing, clicks and submission in Codex and ChatGPT.

[Task memory](GlidePilot/README.md#task-memory) can save the 50 most recent Live desktop task summaries locally across restarts. Review, disable or clear them while muted in **Settings → Memory**.

[Quick decisions](GlidePilot/README.md#quick-decisions) selects relevant context for observations and action results, including window references and access checks. Astra remains the default action model. [Chat checks](GlidePilot/README.md#mac-chat-and-local-diagnostics) verify the selected conversation and focused editor before input.

Live Mac control can type in visually focused custom editors, use function and keypad keys, and click or drag with the middle mouse button. [How custom input works](GlidePilot/README.md#custom-editors-and-canvas-controls)

**Detailed local logs** can save conversation text, desktop action arguments and results on this computer for troubleshooting. They can include private information. [How to turn detailed logs on or off](GlidePilot/README.md#detailed-local-logs)

**Spoken responses** lets you hear Live replies through your audio output. Switch it on or off before or during sharing without changing voice input, captions or desktop control. It starts off and remembers your choice. [Using spoken responses](GlidePilot/README.md#spoken-responses)

Use **Settings → Custom instructions** while muted to save nicknames, preferred apps and other defaults. Your Mac stores them locally. Each Live session shares the full text with OpenAI, including in view-only mode. [How to edit or clear your instructions](GlidePilot/README.md#custom-instructions).

### Pointer and field checks from build 43

This version can check initial click targets against recent frames and a new capture. It can ask the active app to expose missing text controls. See the [control notes](GlidePilot/README.md#first-pointer-action-and-missing-fields-in-build-43).

### Ordered actions from build 42

GlidePilot can run an ordered group of visible clicks, window focus and keystrokes from one model request. It checks the target at each step and sends the final view back. Control stays interruptible. When the model needs to inspect new information, it can request another turn.

While muted, choose **Settings → Session length** for 5, 10 or 20 minutes, or No time limit. On Mac the timer estimates active video and reported action model usage. Tools and Decisions cost extra. Choose Auto, GPT-6.1 Terra, GPT-6.2 Sol or GPT-6.3 Astra (default) under **Intelligence** on the muted panel or in **Session → Intelligence model**. GlidePilot remembers the selection locally. See the [model and billing guide](GlidePilot/README.md#live-action-model).

## Local Navigation and Live

For everyday movement, enable **Control my Mac** and choose **Session → Start Local Navigation**. This separate mode uses the on-device English speech weights included in the Mac download and needs no API key. Try “Open Safari”, “Page down”, “Next tab”, or “Keep scrolling”. Speak to interrupt a scrolling run. **End & mute** remains the immediate local stop.

Use **Start sharing** for open-ended work. Live can now group up to four navigation steps, use named Accessibility controls and request a bounded scroll run. Read the [navigation guide](GlidePilot/README.md#local-navigation) for permissions, supported commands, fallback behavior and timing measurements.

## Before you start

- **Live sessions cost money.** This version uses the OpenAI Live API and requires a project key with access to the configured model, `gpt-live-1.2`. A ChatGPT subscription alone does not enable this mode. The **Test API** button also makes a paid call.
- **Sharing includes every active display and microphone audio.** OpenAI may also receive visible control labels and states, close-ups, window geometry, matching filenames, paths and metadata. Close sensitive content on every screen first. View-only sharing still sends audio and video.
- **Mac control acts without per-step confirmation.** Nearby voices, misleading content and model mistakes can cause unintended actions, including typing in Terminal, sending messages or moving files to Trash. Try a disposable document first. Avoid sensitive tasks.
- **Plan how you will stop.** The app opens muted. Choose **End & mute** or press **Escape** with the GlidePilot panel focused. A spoken stop depends on network and model response. Ending a session cannot undo actions already taken. Sessions stop after five minutes by default. While muted, select **No time limit** in Settings to keep sharing until you stop or the service disconnects. This choice is saved. API charges continue while sharing. Spoken replies default to off.

## Download the Mac app

Build 75 runs on Apple Silicon Macs with macOS 14 or later. The ZIP includes Python and the on-device speech models. [Release notes](https://github.com/herbertstreicher/GlidePilot/releases/tag/v0.11.3-build75) · [SHA-256 checksums](https://github.com/herbertstreicher/GlidePilot/releases/download/v0.11.3-build75/SHA256SUMS.txt)

1. Download **[GlidePilot-0.11.3-build75-Apple-Silicon.zip](https://github.com/herbertstreicher/GlidePilot/releases/download/v0.11.3-build75/GlidePilot-0.11.3-build75-Apple-Silicon.zip)** (531 MiB).
2. Quit any previous version. Unzip the archive and move the entire **GlidePilot** folder to Applications. Keep both apps together. Open **GlidePilot.app**. The app is signed locally and has no Apple notarization. If macOS blocks the launch, review [Apple’s guidance](https://support.apple.com/en-us/102445). Only proceed if you trust the download.
3. For Live sessions, enter your own API key in **Settings**. To remember the key across launches, quit GlidePilot and open the optional **GlidePilot Start.app** in the same folder. See the [Keychain guide](launcher/Keychain.md).
4. Choose a microphone. Grant microphone and screen recording access for sharing. Mac control needs additional permission. Start with a blank document and keep **End & mute** within reach.

## Run from source

Use an Apple Silicon Mac running macOS 14 or later, Git and Python 3.12 with Tk. The steps below are for development. The Mac download includes its own Python runtime. From the repository root, confirm that `GlidePilot/app_version.py` contains `MAC_BUILD = 75` before following the build 75 guide.

```sh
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
