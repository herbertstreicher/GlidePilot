# Launching with a saved API key

Open **GlidePilot Start.app** in the 0.11.3 folder. You can drag that launcher to your Dock. Keep it beside the original GlidePilot.app. Launching GlidePilot.app directly skips the saved key.

The first save puts the key into the local Keychain under **GlidePilot OpenAI API key** and restarts 0.11.3. Later launches set OPENAI_API_KEY for a new instance of the verified 0.11.3 build. Child processes may inherit this variable. The launcher does not set a Mac-wide login variable or start a paid session. If you opened the bare app first, quit it before opening the launcher.

To replace or forget the key, hold Option while opening GlidePilot Start until the management prompt appears. Removing the Keychain entry does not revoke the API key. Quit open copies of GlidePilot to clear their in-memory values.
