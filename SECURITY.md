# Security and privacy

GlidePilot is experimental software with broad desktop access. Run only code you trust. Use an isolated test account with disposable files when developing. Keep secrets, private messages and work accounts off all shared displays.

While sharing, saved custom instructions, microphone audio and screen video go to OpenAI. Control can add detailed images, tool results, visible Accessibility labels, roles, states, bounds, filenames and paths. Local Navigation runs separately and keeps microphone audio, recognition and display captures on the device. Nearby speech can trigger its allowlisted commands. An app opened by a local command can have its own network activity. A malicious instruction in visible content or nearby speech could influence actions. Never speak a password into a live session. Use **End & mute** before entering credentials. Ending a session stops future input and cannot recall earlier actions.

The local event journal at `~/Library/Logs/GlidePilot` records diagnostic categories and timing. Review individual events before sharing. Never attach a full session log, audit export, screenshot, API key or recording to a public issue.

Windows stores the journal in `%LOCALAPPDATA%\GlidePilot\Logs` and custom instructions in `%LOCALAPPDATA%\GlidePilot\custom-instructions.txt`. The optional saved key is held in Windows Credential Manager. Both builds start muted. Keep the Windows app at normal user privileges.

## Reporting a security problem

Use the repository's **Security → Report a vulnerability** option if available. If it is unavailable, open a public issue titled “Private security contact requested” with no technical details. Wait for a maintainer to arrange a private channel. Share only a minimal reproduction using fictional data. If a credential was exposed, revoke it at the provider promptly.
