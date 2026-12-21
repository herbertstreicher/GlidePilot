# GlidePilot for Windows 11 x64

The Windows preview uses build number 44. The downloadable Preview 2 and the source in this checkout share that number. The source also includes newer shared code for speech, temporary microphone mute and detailed local logs. Native testing of those changes is pending. It runs as a normal desktop user. It has no installer service and starts muted.

## Open the portable app

1. Download GlidePilot-Windows-11-x64.zip from the Windows preview release. Check its SHA-256 against the value on GitHub.
2. Choose Extract All. Use a short folder under your own account and keep the directory together.
3. Open GlidePilot.exe. The preview is unsigned. Follow your device’s security policy. Keep Windows security settings enabled.
4. Select the microphone for your headset. If the same device appears several times, try the Windows WASAPI entry. Settings → Microphone privacy settings opens Windows Settings.
5. Under Settings enter an OpenAI project API key. Save key stores it for this Windows user in Credential Manager. Clear the field and choose Save key to forget it. The optional OPENAI_API_KEY environment variable takes precedence on startup. Keep keys out of custom instructions.
6. Settings → Custom instructions saves plain text under %LOCALAPPDATA%\GlidePilot. Each new Live session sends that text to OpenAI. Preferences and credentials are separate on each computer.
7. Choose the session length and optional action model from the Session menu. Control my PC is off by default. With it on, nearby speech can control apps, send messages and change files without another prompt. Choose Start sharing only when ready for API charges. All active displays and microphone speech go to OpenAI. Control adds detailed views, control labels and file metadata. Keep private material off both displays.
8. End & mute stops sharing locally. Escape works while the GlidePilot window has focus. Avoid elevated windows, security prompts and password fields.

## Navigation in Preview 2

While sharing with control enabled, GlidePilot includes a short list of visible controls from the foreground window alongside tool screenshots. The model can use these labels, focus state and temporary IDs to choose buttons, suggestions or fields. Windows verifies the selected control again at click time. Controls can be missing, especially while a page loads. The model can still use coordinates. Control labels are sent to OpenAI and may include personal information. GlidePilot excludes password controls from the list.

To try the update, close Preview 1 and extract the complete Preview 2 archive into its own folder. Launch the new executable and update any shortcuts. Settings and previously saved credentials for the same Windows user remain in place. Mac preferences and credentials stay on the Mac.

## Test the laptop

Run Check Windows.cmd to check imports, the interface, monitor discovery and microphone enumeration without starting a session. For offline speech, turn on Control my PC and choose Session → Start Local Navigation. Try “Open Notepad” or “Page down”. This mode uses the included English speech model and a limited set of navigation commands. End it before starting Live.

For a first Live test, use a blank Notepad document and ask GlidePilot to type a short sentence. Try moving that window to your other display. Check the result before using private apps. The journal in `%LOCALAPPDATA%\GlidePilot\Logs` records timing and diagnostic categories by default. In the source version, optional detailed logging also saves speech as text, typed input, paths and tool results. Turn it off before handling private material. Earlier entries remain on disk. Do not post private logs publicly.

Windows uses the default browser, File Explorer, Windows Search, Windows UI Automation and the Recycle Bin. Some apps hide their controls or restrict screen capture. Apps on the secure desktop and apps running as administrator may reject input. Headset and multi-monitor behavior still need checking on physical Windows 11 hardware. The older single-window ChatGPT option requires a separately installed codex.exe on PATH and a local sign-in. Mac-specific Safari shortcuts and the Keychain launcher stay on macOS.
