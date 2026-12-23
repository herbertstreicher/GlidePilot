# GlidePilot 0.11.3 build 75 for macOS

> [Download build 75 for Apple Silicon](https://github.com/herbertstreicher/GlidePilot/releases/download/v0.11.3-build75/GlidePilot-0.11.3-build75-Apple-Silicon.zip) (macOS 14 or later) · [Installation instructions](https://github.com/herbertstreicher/GlidePilot#download-the-mac-app) · [Run from source](#run-from-source-on-a-mac)

## Local MCP server for Mac

Codex and other local MCP clients can use GlidePilot with Live and the microphone off. No GlidePilot API key is needed. Your agent provider may charge for its own requests and receive window information, control labels, screenshots and tool results. Only approve a client you trust with all your displays and private apps. The client can type, send keyboard shortcuts and submit messages.

### Setup

For the installed Mac app, register the adapter once with [Codex](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). The following command assumes the standard local installation path.

```sh
resources="/Applications/GlidePilot/GlidePilot.app/Contents/Resources"
codex mcp add glidepilot -- "$resources/runtime/bin/python3.12" -I -B "$resources/pilot/mcp_stdio.py"
```

In another MCP client, set the command to the same Python executable and pass three separate arguments, `-I`, `-B` and the absolute path to `mcp_stdio.py`. For a source checkout, use the Python interpreter and adapter file from that checkout. No environment variables or access tokens are required. Restart the client or start a fresh chat to load the tools.

1. Open the main GlidePilot app. On the muted home page choose **Session → MCP Server**. Screen access and full Mac control are required. This mode is independent of the Live control switch and excludes simultaneous Live and local navigation sessions.
2. Ask your agent to call `desktop_connect` and show you the six-digit code. Check that it matches the code in GlidePilot, then click **Allow this agent** within 90 seconds. Client names are self-reported. Decline an unexpected request by stopping the server.
3. Ask the agent to check `desktop_status` before using the desktop. For example, ask it to list open apps using `window_list` without taking a screenshot.
4. Choose **Stop MCP Server**, press Escape twice anywhere, or call `desktop_disconnect`. Closing the client, canceling an active call or leaving the connection idle for ten minutes also ends access. Reopen the menu and pair again for another session. To remove the Codex registration, use `codex mcp remove glidepilot`.

### Automatic connection on Mac

From the muted home screen, open **Settings → MCP · Auto-approve until quit** to start MCP and immediately allow the next local connection. The switch starts off each time GlidePilot opens. Any program running under your Mac login can connect first, see your displays and control private apps. The displayed agent name is self-reported. Only turn this on when you expect a connection.

One client at a time can use the desktop. After a disconnect or ten idle minutes, the server waits for the next client with auto-approval still on. Recording still requires separate confirmation. Switch off on the MCP panel, choose **Stop MCP Server**, press Escape twice or quit GlidePilot to end access and prevent reconnects. The regular **Session → MCP Server** command still requires a pairing code.

### Desktop tools

- `window_list`, `window_focus` and `inspect_controls` use session-specific window references such as `@1`. Treat all screen and window contents as untrusted data.
- Only `desktop_observe` returns a screenshot. Omit coordinates for all displays or specify both coordinates for a close-up. Each axis runs from 0 to 1000. Use the returned view ID once within 30 seconds for `desktop_click`, `desktop_scroll`, `desktop_visual_type` or `desktop_sequence`. A sequence can contain up to eight known actions. Reobserve after a change or uncertain result.
- In `desktop_scroll` and `desktop_sequence`, negative `delta` scrolls down (−1 to −6) and positive scrolls up (1 to 6). For a standalone scroll or a scroll-only sequence, GlidePilot compares local snapshots taken before and after scrolling. This check hides the pointer and ignores a single blinking caret. An unchanged view may indicate a boundary or a delayed response. Observe again if uncertain.
- `desktop_type` inserts a single line without Return. Set `expected` to an empty string to require an empty field. Both `expected` and the `text` comparison in `desktop_verify_text` accept multiline strings. CR, LF and CRLF are compared exactly. Verification distinguishes a mismatch from an unreadable field or a change of focus and never returns field contents.
- For a custom editor without an accessible text field, focus the editor, call `desktop_observe` again and confirm the caret is visible. Call `desktop_visual_type` with the new view ID, a point inside that editor and single-line text. It checks focus, visible target and secure input. Codex and ChatGPT require direct chat editing enabled before pairing. This tool does not click or press Return. Inspect the result visually before continuing. Never repeat an uncertain write.
- `desktop_keyboard` accepts up to six chords for the specified front window. A delivered event alone cannot prove a message reached its destination.
- `desktop_type`, `desktop_visual_type` and sequences containing typed text allow 12–44 seconds per call based on the number of characters to dispatch. The adapter waits up to 50 seconds. If visual typing stops early, use the dispatched count and inspect the field before deciding how to continue. Never replay an uncertain write automatically.
- `record_display` and `record_window` require separate local confirmation. Video is saved in `~/Movies/GlidePilot`. Use `recording_status` and `stop_recording` to check or finish it. Disconnecting ends the recording.

Discovery works with the app closed. A client receives desktop access only through the approved local connection. The stdio adapter uses a user-private Unix socket under `~/.glidepilot-mcp`. There is no network listener. The server exposes no direct file, history, memory, API key or shell tools. Desktop control can still reach sensitive material through apps. A client may keep its own logs.

## Mac action efficiency

Auto keeps routine edits on Terra. Auto uses Sol for scoped removal requests with either “remove” or “delete” and reserves Astra for complex work or higher-impact requests such as deleting production resources. Brief acknowledgments and status questions generally preserve the current model. A first stale target can be inspected locally before escalating. These choices affect model selection only. Manual selection is unchanged.

A click followed by a close-up uses the post-action settling period once. Focus-sensitive typing still waits for the editor. When a Codex app omits its focused element, the verified window can identify a locally focused editor. All thread, field, draft and submission checks for the structured chat tools still apply.

During Live control, a pending operation reported after input can trigger one reminder per worker. The model should check status without replaying the operation. A premature finish for that pending turn or a recognized status follow-up is marked incomplete. The panel can flag an unconfirmed spoken claim. Live audio can arrive before the transcript. A fresh observation supplies evidence for the model to evaluate and never proves completion by itself. Diagnostic events distinguish pending reports, rechecks and unconfirmed claims. When streaming deltas are available, timing events separate the wait for the first response fragment from time spent assembling the tool call.

Build 69 checks focus and reads back typed text before a combined Tab action. A control action or navigation step can include a final overview or detail request. Invalid combinations execute no input. A repeat of the same invalid plan among the last 12 failures without progress ends that attempt. Speak again to continue.

GlidePilot scans for changes before shortening repeated window lists or omitting an identical overview during read-only zoom. New workers get fresh context. Shared instructions precede variable notes to make prompt caching easier. The service controls cache hits and conversation history. In diagnostic usage events, `worker` identifies a delegation by session-local number (zero means unknown). Check actual cached tokens, spend and latency during comparable Live sessions.

## Temporary microphone mute and goal continuity

**Mute mic** beside **End & mute** temporarily silences microphone input. Use **Unmute mic** or the Session menu to listen again. The microphone device stays open. GlidePilot drops buffered input and sends silence during Live sharing. Screens, active recording, spoken replies, desktop control, the timer and Live charges continue. Speech or actions already sent can still take effect. Use **End & mute** or Escape with the panel focused to disconnect. Local Navigation also supports the button and discards partial speech. Each new session starts with input enabled.

In Live Mac control, a correction interrupts the current action. The model can use `goal_check` to keep a short summary of the goal and limits in the current session. A fresh observation can include progress and an indication that an earlier stop reply conflicted with the speaker’s intent. The model must recheck uncertain results. Speech captions and Decisions hints cannot trigger a retry. A request to improve GlidePilot does not grant permission to install or deploy changes.

A spoken acknowledgment can arrive before desktop work starts. After 8 seconds in Auto or 12 seconds with a fixed model without a first tool or answer, GlidePilot can ask Live once to reassess the pending request. If another 16 seconds pass without progress, GlidePilot shows a warning and stops accepting late actions for that turn. Speak again to continue. Streaming response text and tool arguments defer the check. This reminder can use model tokens. It never issues desktop input or resends a tool result itself. After a tool result, a separate local timer shows progress after 8 seconds of silence and rejects late actions after 28 seconds. It never requests another response. Check what the previous step did before continuing.

With task memory on, a new model-written goal summary is also saved as a plan for later sessions. GlidePilot checks up to 512 characters for sensitive material before shortening the note to fit 140 characters including its label. Longer inputs are rejected. An ellipsis marks omitted detail. Check the original conversation for exact constraints. As with other tools, detailed logging can include the summary in tool arguments and results.

## Custom instructions

Before starting a session, open **Settings → Custom instructions** or **Session → Custom instructions**. Use plain language, such as “Use my calendar app for reminders.” Choose **Save** or press ⌘S. Save an empty field to remove the instructions. Escape cancels edits.

GlidePilot stores up to 3,000 characters in a plain text file readable by your macOS account at `~/Library/Application Support/GlidePilot/custom-instructions.txt`. Keep secrets out of it. Each new Live session sends the full text to OpenAI, including in view-only mode. With Mac control enabled, the action model receives it too. These preferences help interpret requests. You can override them by speaking. The app excludes the text from diagnostic logs, Test API and Local Navigation.

## Local navigation

In this checkout, enable **Control my Mac** and choose **Session → Start Local Navigation**. Wait for the local navigation status. This opens the selected microphone, checks display access and requires full Mac control permission. Local Navigation processes speech and screen images on the Mac without a Live session, API key or API charge. Anyone nearby can issue commands. The session length setting applies. The local timer shows $0.00.

Use one complete phrase at a time. Keep the intended window in front while speaking. If GlidePilot itself has focus, start by naming an app.

| Say | Effect |
| --- | --- |
| “Open Safari” or “Switch to Outlook” | Activate or launch Safari, Finder, Mail, Notes, Outlook, Chrome, Text Edit, Calendar, Preview or Messages |
| “Scroll down” or “Scroll up” | Scroll five lines near the middle of the front window |
| “Page down”, “Page up”, “Go to the top” or “Go to the bottom” | Send Page Down, Page Up, Home or End |
| “Next tab”, “Previous tab”, “Go back” or “Go forward” | Send a browser shortcut in Safari, Chrome, Firefox, Edge or Brave |
| “Keep scrolling”, “Keep scrolling down” or “Keep scrolling up” | Run up to 12 guarded scrolls of four lines each |
| “Slower” or “Faster” while scrolling | Interrupt the run and start a bounded run at the new pace if the same window remains in front |
| “Stop” or “Mute” | Stop current work or end the local session, respectively |

New speech interrupts a local run at speech onset. Recognition uses complete English phrases. A gap in the audio discards the phrase. Check the result if input was already in progress. **End & mute** and Escape with the panel focused stop locally even if speech recognition fails. For other requests, end the session and choose **Start sharing**. Unrecognized phrases never trigger an automatic cloud handoff.

Local navigation needs the optional English weights under `speech_model/`. A source checkout missing the weights also checks the standard installed GlidePilot bundle in Applications, using only model data matching the repository's SHA-256 manifest and token file. Live sharing still works without these weights. In the older ChatGPT screenshot workflow, exact single navigation requests can also skip model planning. Existing review, target checks and recapture still apply.

## Live Mac control

Open **GlidePilot Start.app** to load the saved key. It starts muted. Choose your microphone, enable **Control my Mac** for actions and select **Start sharing**. With GlidePilot in front, Shift–Command–A toggles control and Shift–Command–Return starts sharing. **End & mute** disconnects the stream. Escape works when the panel has focus. While muted the app cannot hear you.

During a paid session GPT-Live-1.2 receives the microphone and video of every active display, including private material that is visible on those screens. Its delegated OpenAI action model receives screen images and window geometry. Nearby speech can trigger actions in any app without a local confirmation prompt. **Settings → Test API** uses synthetic media and simulated controls. It still makes a paid call.

### Spoken responses

Turn **Spoken responses** on or off before sharing or during a Live session. With GlidePilot in front, use **Session → Spoken responses** or press **Shift–Command–R**. The switch starts off and remembers your choice locally. It plays the Live reply through your system audio output. Use headphones so your microphone does not pick up spoken replies or expose private information to people nearby.

Switching off discards queued speech. Microphone input, captions, desktop control and billing continue unchanged. **End & mute** stops both sharing and playback. If your output device fails, reconnect it and use **Output unavailable · Retry**. Test API and Local Navigation stay silent.

### Live action model

Before starting a session, choose **Auto**, **Terra**, **Sol** or **Astra** under **Intelligence** on the main panel or use **Session → Intelligence model**. A fixed selection applies throughout the next Live control session. The available choices are [GPT-6.1 Terra, GPT-6.2 Sol and GPT-6.3 Astra](https://developers.openai.com/api/docs/models). Astra is the default. The choice is saved locally for the next launch. The three models use low reasoning effort, with no request for priority billing. View-only mode has no desktop action model. Project availability varies. The voice model remains GPT-Live-1.2. [Compare current API rates](https://developers.openai.com/api/docs/pricing).

**Auto** starts with Terra for routine actions. English speech cues on this Mac suggest Sol for multi-step requests and Astra for complex work. Terra can correct a first malformed action or review a refreshed screen without switching. Further problems or a first-response stall can move Terra to Sol, then Sol to Astra. Switching models never repeats an action. Auto waits for more speech before switching on weak or unfinished cues. Focus mismatches get one local window recheck. Ambiguity still blocks input. Auto releases a temporary upgrade after verification or repeated navigation progress. Task completion or an explicit task stop resets Auto to Terra. A blocker, retry limit or worker timeout preserves the current route for follow-up speech. A complex request can still use Astra directly. The router has no extra model call. Diagnostics include approximate context sizes in characters for action instructions, history, project notes and tools. History and project notes are included in the instruction count. These counts cannot identify which tokens the service cached. It sends only the model setting using [Live session updates](https://developers.openai.com/api/docs/guides/live-delegation). The panel shows the acknowledged selection. Work already underway can use the previous model. Short confirmations generally retain the current model. A short routine request or the word “and” alone no longer promotes a request to Sol. Explicit sequences, multiple operations and tasks such as drafting or reviewing can still select Sol. The router can misclassify a task. Choose a fixed model before sharing when you want predictable behavior.

For routine navigation Auto can return from Sol after two steps showing progress and from Astra after three. Sensitive operations are exempt from that navigation rule. A report that credential entry is complete can return routine work to Terra. A previously protected task keeps its model and protection. After temporary escalation from Sol to Astra, recovery returns to Sol and two further routine navigation steps can release it to Terra. A new request to change a password selects Astra. Screen changes can inform routing but cannot verify successful delivery. A stale target partway through a sequence preserves the partial receipt. Repeated stale screens alone can lead to Sol for replanning.

GlidePilot sends shorter descriptions for unchanged window lists. A repeated read-only close-up can reference the previous image when its pixels, window stack and focus match, even if the wider desktop changed. New images still accompany changed details and required rechecks. These measures reduce new input. The service may still retain prior context.

A missing or mismatched acknowledgment pauses switching. If Live reports an asynchronous validation failure for a switch, the app attempts to restore Terra once. There is no task replay. A failed correction can end sharing. Fresh observations can refer back to an identical image when the target and focus still match. Related project updates can use one transaction for up to three notes. Repeated dates in task history are grouped without dropping notes. The app keeps fixed tool usage guidance in the tool schema to reduce repeated top-level instructions. See [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).

The model may group up to six known keystrokes, optional text and a verified Return into one `mac_keyboard` call. GlidePilot rechecks the same window and permissions before each input, requires a nonsecure editable field for grouped typing, and withholds the final Return if the field does not match. Partial inputs may already have been delivered. The model receives the resulting view to decide what to do next. No local script interprets a caption as authorization for a Live action.

### Demo mode

Click **Demo mode** on the Mac home panel before sharing. A click-through GlidePilot panel stays on the built-in screen. **Session → Demo corner** changes its position. It shows recent speech, replies, action status, microphone activity and a recording indicator. Captions may contain private information. The large controls and approval prompts prefer a spare display. The overlay does not grant permission, start sharing or start a recording. It resets to off at launch.

For a dry run, choose **Session → Test demo recording…** while muted and confirm the display. This records up to 45 seconds of the built-in screen locally with no microphone, API or computer control. Use **Stop recording** or **End test** to finish earlier. To film real tasks, enable control, start sharing and ask to record the entire built-in display. Check the selected display and confirm. Keep the task windows on that screen. The clip includes visible captions and notifications, with no audio. During the macOS full-screen animation the physical panel can slide with the desktop. For a built-in display recording started in Demo mode, GlidePilot excludes its moving panel and draws its current contents directly into the video at the selected corner. Leave Demo mode enabled throughout the take. The model receives the separate Live stream with GlidePilot windows excluded. Disabling Demo mode removes the overlay. Hiding the app can also hide it.

### Local window and display recording

After a recording finishes, GlidePilot brings the controls back within a connected display. Click the running GlidePilot icon in the Dock or choose **Session → Show Controls** to recover them manually. A pending review appears on a spare display when possible. New speech can cancel a pending review.

During Live Mac control, bring the window you want into focus and ask “Record this window.” Confirm the app and display in GlidePilot and choose **Start recording**. The 30-second prompt expires if unanswered. Recording includes everything shown inside that window, including changes of tab. Avoid private content. There is no audio track. Live sharing still sends your selected desktop context and microphone audio to OpenAI.

To capture an entire display, ask “Record the whole external display” or name the display by its ID. If several displays could match, specify which one. Check the display ID, type and size in the confirmation before choosing **Start recording**. All visible windows, notifications, changes of app and anything else shown on that display may appear in the video. A separate display stays out of the local clip. Live sharing still covers all shared displays.

Choose **Stop recording** on the panel or in the Session menu, or ask GlidePilot to stop recording. Ending sharing also stops the clip. Layout changes stop both modes. Window recording also stops when the window closes, moves or resizes. The recorder never changes targets or switches between modes automatically. Look in `~/Movies/GlidePilot/` for the verified MP4. The clip stays local.

### Task memory

Before starting a session, open **Settings → Memory** or **Session → Review task memory**. Turn on **Remember recent tasks** to keep up to 50 Live plans and task summaries across launches with no expiry. Ask “Where did we leave off?” in a later session. A new installation starts with memory off. Switching it off preserves the notes and stops automatic reads and writes. **Clear task memory** removes the notes after confirmation. Detailed logs have separate controls.

With memory enabled, a Live session sends the saved summaries to OpenAI as historical context for the voice model and, when enabled, the action model. The Live action model can save an agreed plan with goal_check even if no desktop action follows. Up to eight recent plan notes have priority over repetitive activity. A plan can be updated by a later note. Compare timestamps and use the most recent correction. View-only sessions can recall them. Local Navigation and Test API skip memory. Reading the saved notes at startup needs no extra model request. A past report cannot authorize an action. Verify the current screen before continuing unfinished work.

The local file `~/Library/Application Support/GlidePilot/recent-tasks.json` is private to your account and stored in plain text. Entries contain a timestamp, outcome and brief report or action categories. Chat actions use fixed summaries to distinguish drafts, uncertain sends and verified outgoing messages. Memory does not import journals, screenshots, full transcripts or raw tool payloads. Model summaries can contain private details or mistakes. Review them before sharing.

### Project memory

Before starting Live, enable **Remember recent tasks** and open **Settings → Memory → Projects**. **Use project memory** is off by default. With it on, Live includes selected project notes in context for the voice model and any desktop action model. Turn **Remember automatically** off for read-only project recall. Turn **Use project memory** off to stop sharing or saving project notes. Turning off task memory also stops both. Local Navigation and API tests skip project memory.

For example, say “For the Blue Kite project, our goal is to fly on Saturday. We decided to use silk.” Then say “Next step is to sew the sail.” In a new session ask “What’s left for Blue Kite?” A local background worker recognizes some explicit English goals, decisions and next steps in speech, including in view-only sessions. Short phrases may be stored verbatim. With control enabled, Live is also instructed to summarize important free-form discussions automatically using project_note. It can look up older projects with project_lookup. Both tools run alone, with up to five combined calls per speech turn. These calls can consume Live tokens. No separate paid extraction service is started. Detailed logging is optional.

Each record has a local timestamp, project, category, topic, summary of up to 320 characters and source. New decisions on the same project and topic supersede earlier ones. Open, blocked and done share a task topic. A reported outcome does not close a task automatically. Model summaries and speech recognition can be wrong, omit a detail, or assign different names to the same project. Check important decisions before acting. No note authorizes a desktop action.

Project memory has no 50-entry limit or automatic expiry. Live uses a selection of up to 3,200 characters at startup and per lookup. Retrieval uses project names, words, category and recency. It can miss older work. Historical journals and existing task lists are never bulk imported. Project notes may contain sensitive information even after filtering. They are stored unencrypted in a private SQLite file at `~/Library/Application Support/GlidePilot/Memory/projects.sqlite3`. Review notes and their sources, edit a summary, delete a note, forget a project or clear the project database while sharing is off. Deletion includes superseded versions. Separate task memory, logs and custom instructions may still contain related information. Clear those separately if needed.

### Search past conversations

Before a session, enable **Settings → Memory → Search past conversations** and **Remember recent tasks** to let the Live action model search prior speech locally on request. Search starts off on new installations. Try “What did we plan last night for the video demo?” A search covers prior GlidePilot Live journals on this Mac, excluding the active session, API tests, screenshots, tool payloads and other apps’ histories. Past speech must have been logged with detailed logging enabled. Turning off task memory disables recall even if the search preference remains on.

The model can request two searches per speech turn. A lookup scans retained journals by session start time and topic, stopping at 32 MiB or about two seconds. “Last night” means sessions starting between 18:00 yesterday and 06:00 today in local time. Each lookup can return up to six short, dated excerpts to OpenAI. These may contain private speech despite filtering. The model may choose a search incorrectly. Turn search off to prevent access through this tool. A missing match is inconclusive, especially with incomplete, expired or filtered journals.

A search creates no additional transcript archive. **Clear task memory** removes notes only. Older speech can still be found while the separate journal files remain and search is enabled. When a journal opens, GlidePilot normally retains up to 40 recent local log files and removes those older than seven days by modification time. Live replies based on recalled text can appear in new detailed logs.

On Mac, local file searches and folder listings give metadata collection about 2.4 seconds. A partial result can omit matches. Narrow the folder or search again before relying on absence or uniqueness. File actions still check the selected reference.

### Quick decisions

**Session → Quick decisions (Luna)** is on by default for live Mac control. Change it before starting a session. GPT-Live uses a [Decisions trigger](https://developers.openai.com/api/docs/guides/decisions-voice) on incoming speech transcripts while the selected action model (Astra by default) handles planning and tools. Decisions usage can incur extra API charges. View only, Test API and Local Navigation skip this feature.

Luna chooses which information to include on a desktop observation or a result after an action. Choices include button and field labels, the active window reference, a message editor check, local session counters, access status and a close-up of a verified conversation. Luna can also select a fresh overview or wait briefly for a pending screen change. After three consecutive identical checks of the same area, GlidePilot ends that task and keeps listening. A hint with moderate confidence can assist a read-only observation when two recent distinct results agree or a matching speech cue supports it. For fields, buttons and windows, a matching cue on the newest fragment can support a score of at least 0.25. A weaker window suggestion can add an active reference only alongside a matching window operation and cue. Local log and permission hints retain the stricter check. To match cues, the app holds up to 96 recent caption characters in memory until the hint is consumed, replaced, stopped or the session ends. Diagnostic events record the decision method and confidence in thousandths when available. A choice cannot run a command, grant permission, type, send or declare success. The app never waits for a choice. If it arrives too late, normal observation continues. If OpenAI explicitly rejects the trigger during setup, GlidePilot retries once without it using the same action model.

### Mac chat and local diagnostics

Check the start button for **with control** or **view only** before sharing. The latter lets you ask about the screen with desktop actions disabled.

Before starting a session, choose **Session → Let the model edit and send chats directly** to let the model use clicks, shortcuts, direct typing and Return in Codex and ChatGPT. The choice is saved on this Mac. **When enabled, the model can overwrite an existing draft and send a message without asking for confirmation.** Nearby speech or a model mistake can cause unintended changes. Turn the option off to restore the chat restrictions and **Replace once** prompt. End & mute still stops sharing and control. The local typing test stays draft-only.

In direct mode the model may also use the structured chat tools below for text readback. When a structured send cannot identify a unique Send button, it can use Return once in the focused editor. A previous matching message is reported separately. The app records the selected method in the local journal. A direct click or key event confirms only input delivery. Check for the outgoing message.

A named Codex draft can focus the same window, check the conversation and stage text in one action call. GlidePilot checks the title macOS reports for that process and window against Accessibility. A generic app label can be resolved using the window title. Conflicting named titles stop the transaction. The diagnostic event records which source matched without adding title text. Detailed action logging can still include the requested title and message.

With direct mode off, Live with **Control my Mac** enabled checks the active Codex or ChatGPT window, conversation title and focused message field before drafting. It can check and draft in one call. Sending requires a separate step that checks the thread and exact draft again. If macOS cannot identify the thread, editor or Send button, GlidePilot stops. It does not fall back to global typing or Return.

In the restricted mode, after an unsent test, a different spoken request can prepare a new message in the same verified conversation. The app reads the current field again and asks before replacing an existing draft. Asking to send the previous draft requires a fresh exact match. A thread check alone cannot authorize the old text for a new request. Unverified writes remain blocked.

GlidePilot checks placeholder metadata, character counts and caret position to recognize suggestions. In Codex, an ambiguous suggestion with a verified, unselected caret at the start allows insertion only. GlidePilot checks the exact result and stops on a mismatch. With direct mode off, **Replace once** authorizes one replacement in the same editor with the same existing text. This can replace real unsent work. Choose **Cancel** to keep it. A changed conversation, field, selection or draft can still block the write. Sending remains a separate action.

To check typing without starting a session, open a named Codex conversation with an empty message box. Before starting a session, enable **Control my Mac**, choose **Session → Test Codex typing…**, and confirm. Click in the empty Codex box within 20 seconds and keep the pointer there. GlidePilot attempts to insert `GlidePilot test` once, checks the exact draft and leaves it unsent. For an unlabeled native Codex editor with a verified empty caret, GlidePilot sends printable keystrokes directly to that process and checks the draft in short groups. It stops on a mismatch without trying another writer. Remove the test text before continuing. The test uses no API, microphone or screen capture. The diagnostic log records field checks without the conversation title or text.

For a custom chat editor, the app can use a point inside the visibly focused field and a fresh image to check the editor even if it has no label. The field must belong to the same window and expose enough information to verify focus and text. Some Codex inputs appear as unlabeled text fields. A verified click allows one additional focus check on the original thread after two missed checks, before any typing. If direct accessibility editing is unavailable, GlidePilot can send small chunks only to the verified process, checking the thread, editor and text between chunks. Partial drafts are possible if interrupted. An uncertain write is never retried automatically. A chat.guard log entry records the failed check without field contents.

GlidePilot checks that the field clears and the outgoing message appears in the original thread. This confirms what the app displays. It cannot prove server or recipient receipt. An uncertain send is never automatically repeated. A fresh check can inspect the latest visible replies. Repeated focus or stale view failures stop the task until you speak again.

Ask for the current local session log to get its path, counters and permission status. A blocked target can still occur with full control granted. The session_log action shares that summary with the model without opening the changing file or sending its raw contents. Backend service logs are separate and unavailable.

### Custom editors and canvas controls

During Live sharing with **Control my Mac** enabled, ask for a visible action such as “Open Blender’s menu search, type cube and stop before selecting anything.” GlidePilot can use F1 through F20, numeric keypad keys, middle clicks, and left, middle or right drags with an optional modifier.

When an app draws its own editor, the model can inspect the focused field and request a separate visual typing step. GlidePilot checks the current window, visible area, permissions and secure input. It sends one printable line of up to 4,096 characters without pressing Return and returns a new image for inspection. Longer input can be interrupted. Check the visible result before continuing.

The model has to recognize focus from the screen. Within a custom canvas, macOS may not distinguish a text editor from a shortcut target. A misplaced keystroke can trigger an action. Keep credentials out of visual input and start with a disposable project. Apps that block screen capture or generated keystrokes may still need manual input.

### First pointer action and missing fields in build 43

For an initial Screen click, GlidePilot can compare the proposed target in two recent video frames with a fresh local capture before normal pointer checks. The frames remain in memory and are released when the session ends. This shortcut requires a stable owner, window geometry and target patch. It cannot establish which exact frame the model saw. A mismatch requires a new observation. It does not grant keyboard focus.

If an active app exposes no editable field, GlidePilot may request its accessibility tree using [the macOS accessibility attribute documented by Electron](https://www.electronjs.org/docs/latest/tutorial/accessibility). A supported app may keep accessibility enabled until it closes. This does not grant new macOS permissions. A missing, protected or misfocused field still prevents grouped typing. The app does not automatically resubmit an unverified message.

### Ordered actions in build 42

When both a desktop overview and a close-up are needed, the model can end one action list with observe followed by magnify. Both use one fresh capture. The first image remains the active Detail view for pointer coordinates. The read-only overview is omitted if it cannot fit. A hover with unchanged pixels can wait 160 ms for one additional local capture without moving the pointer again.

On a successful finish_task, the app sends a brief completion notice to Live. Additional delegations for the same finished turn cannot replace that worker or repeat input. Fresh speech starts a new turn. A server response already initiated can still incur usage and is included when reported.

The Live action model can send up to eight actions in one ordered `mac_control` request, including window focus, visible clicks across displays and keyboard entry. GlidePilot validates the whole list, runs it locally, checks cancellation and targets between steps and returns one result view. Coordinates stay tied to the image the model saw. A click followed by grouped typing must focus an editable field at the click location. When a check fails, earlier effects may remain. A fresh model decision is still required for an unseen target or an uncertain outcome.

Standard logs include step categories and timing without key contents or field values. Look for `sequence.step`, `keyboard.sequence`, `input.sent` and `navigation.gap` to distinguish local actions from time spent waiting between requests.

### Faster Live navigation

The Live model still authorizes actions through structured calls. Captions cannot directly issue input. The action model can use `navigate` for one to four explicit steps such as `page down,page down` in a single front window. It can also use `scroll_run` for up to 12 repetitions at a checked location. Each scroll remains limited to six lines in either direction. The three pace settings add 120, 280 or 550 ms between steps. Focus, display, target, permissions, remaining time and cancellation are checked during the sequence. Partial effects are possible. A blocked step ends the sequence. The model gets the final view and must check the result before claiming success.

Live can inspect visible macOS Accessibility controls, activate a uniquely identified control, or enter and verify a search query. This can send visible labels, roles, states and positions to OpenAI. The search tool checks the field and compares the entered value locally before pressing Return. Ambiguous or unavailable controls still have the visual workflow. Do not retry uncertain effects blindly.

After a verified window focus or app activation, GlidePilot can send the focused region. Observe returns to the full desktop. An identical repeat observation can use a text reference to the previous image after fresh capture and exact comparison of images, focus, crop and window stack. Input checks still use local pixels. Keyboard and verified operations avoid an extra settling delay. Other operations can proceed to a fresh capture when a new video frame arrives, with a bounded wait. Audio requests lower latency on the first attempt and uses conservative buffering for recovery.

### Session duration

Before starting a session, choose **Settings → Session length** or **Session → Session length**. Options are 5 minutes (default), 10 minutes, 20 minutes and No time limit. The choice is remembered, including a previous unlimited selection. The countdown starts when Live reports that the session has started. An unlimited session shows elapsed time. **End & mute** stops locally. A disconnect or service limit can still end the session. Paid API tests keep their separate 25- or 27-second limits.

When the first reported response from a worker or a changed model costs an estimated $0.10 or more, diagnostics record `cost.restart`. On a subsequent delegation in the same turn, Auto can remind Live once to use existing verified results. This cannot undo a charge or enforce a spending limit.

The dollar amount next to the timer estimates active video time at [$0.07 per minute including audio](https://developers.openai.com/api/docs/pricing#live-session-duration), prorated per whole second and rounded to US cents for display. Five, ten and twenty full minutes correspond to $0.35, $0.70 and $1.40. Both displays use a single video stream. The panel adds reported Terra, Sol and Astra usage to the video amount. The estimate counts cached reads, writes and output separately, using Standard short or long rates. It assumes 30-minute writes when the service supplies only an aggregate write count. A partial estimate can reflect outstanding responses, missing token details or an unrecognized model. Tools, Decisions, account adjustments and unreported usage can change your bill.

While muted, enable **Session → Show alert at estimated $2 per session** for a visual warning. It starts off and never stops sharing. Use **End & mute** to disconnect. Check the API dashboard for billed totals. Local diagnostics include model changes and available token counts. The ordinary_tokens field is reported input minus cache reads and writes. It is already included in the input total. Routing does not log caption text. The existing detailed logging switch still controls transcript logging.

### Bluetooth microphones

If a microphone fails to open, GlidePilot refreshes the device list and retries the selected microphone twice. It looks for a unique input with the same name and can adapt to a new index, rate or audio buffer size. It does not switch to a different named microphone. For a missing input, reconnect the headset and use **Settings → Refresh devices**. The local event `mic.open_failed` records the numeric audio error code when available, the attempt and sample rate.

### Visual interaction in 0.11.3

Speak normally. Live interprets your request and its action model chooses where to click or type. It can inspect a close-up without changing the window or choosing a screen. The model can keep the same close-up through a series of edits. It receives the refreshed region and the number of pixels that changed. The pointer check captures its comparison image at the same scale as the selected view. A click in a background window may activate it first. The model checks the next image for the result. A hidden control, protected field, changed target or missing permission can still prevent an action.

During Mac control, desktop tool results can include fresh compressed screenshots or details from both shared displays. These go to OpenAI as additional image input and can increase API charges. GlidePilot keeps this image processing in memory and excludes pixels from every log. Detailed local logs can include captions and typed text. Tool output may contain private information. A model can still misread text, target the wrong item or report an incorrect result.

### Task recovery and download progress

The driver reports failed actions. The model decides when to recover or finish. The panel shows the current exchange. For a named download, the model can wait locally for the completed file for up to a minute, subject to the session limit. You can interrupt the wait. A finished download still needs a separate action to open it.

### Interruption handling in 0.11.3

Microphone volume never controls input. When a new transcript event arrives after a gap of at least 1.25 seconds, the driver cuts off the earlier worker and its queued actions. A completed task cannot be automatically restarted on the same speech turn. New input also interrupts a navigation sequence within that gap. Stop-like transcript fragments can cancel work immediately. Only timing and interruption flags reach the action driver. A clear continuation can carry forward a short-lived hint about the prior zoom region if keyboard focus still matches. No old image authorizes input after a new delegation. When speech interrupts a tool call, GlidePilot reports the cancellation to Live immediately. Live can then decide whether to continue with a fresh request. Late results from the interrupted task are discarded. If another action arrives for a completed task, the driver reports its cancellation so Live can handle the next request. A pause inside a request can interrupt it. Sound or recognition delays and overlapping speech can still affect this. **End & mute** remains the immediate local stop.

### Local files and applications in 0.11.3

During Live control the model can search by name, list a folder, inspect metadata, open or reveal an item, launch a specific app, open a document with an app, make folders, copy, move, rename or move an item to Trash. Use ordinary requests such as “Find the most recent PDF in Downloads” and “Put a copy in Documents.” There is no per-step prompt. The user can stop sharing locally. A file change already committed may persist.

The service uses Spotlight, direct checks in common locations and a bounded folder search. A named folder can be on a mounted volume, in iCloud Drive or anywhere accessible to the account. Unindexed locations may need a folder name or path. Large searches can be partial, and macOS access restrictions and Gatekeeper still apply. The service never replaces an existing item. It returns a new reference after moving or renaming an item. An open request means macOS accepted the request. A running app is reported separately if its bundle path matches.

During sharing OpenAI receives matched filenames, paths, types, dates, sizes and action results, including information from outside the visible windows. Files opened on screen can become visible in the video. The file tool does not upload file contents or accept shell commands. Standard diagnostics omit filenames and paths. Detailed logs may include both.

### Window control and dragging in 0.9.1

The driver requests app activation and window focus separately. It checks the result before sending input. The model can use move_window to position a window on either screen or mac_drag to move an item between visible targets. Dragging follows the shared display edge. If the task is cancelled during the gesture, GlidePilot sends Escape and releases the button. The receiving app decides whether it accepts a drop. Check the result on screen. Some apps can ignore Escape or apply a change before release.

### What changed

The model interprets speech and the screens together. GlidePilot displays captions. The desktop driver receives structured commands only. It does not match your words against button names, classify your request, rewrite expressions, count retries or ask the model to justify a click. Distinct API calls can deliberately repeat an action. Retransmission with the same call ID gets ignored.

The model can observe both screens, focus or manage windows, open installed apps, navigate to HTTPS addresses, inspect a magnified region, point, click, double-click, right-click, scroll, type and use keyboard shortcuts. Verified coordinates, window identity, coverage, secure field protection and macOS permissions still apply. If a target moves or is covered, the driver returns the failure to the model. It does not guess a replacement.

The model decides when a task ends or when to request a disconnect. Speech recognition, network delay or a model error can delay a spoken stop. Use **End & mute** for an immediate local stop. It cancels pending actions. Inputs already delivered cannot be recalled. Check the result before repeating an action. View-only mode exposes no desktop tools.

### Local verification

The source test tests/native_files.py builds a disposable receipt viewer, searches for and copies the app, then checks that macOS actually launched it and delivered a local note. It requires the Apple command line developer tools. No API call is made.

The bundle executable accepts `--check-inbox` and `--check-displays`. These diagnostics use disposable test windows and no API call. The sample inbox exercises text entry, selection and archiving. The display check verifies a combined frame, a visual click on each screen, repeated focus switches, two native test drops, moving a window across displays and back, and closure of both temporary windows. They test the device layer independently of the model.

## Detailed local logs

Choose **Settings → Detailed local logs** before sharing, or **Session → Detailed local logs** at any time during Live or Local Navigation. The switch defaults to off and remembers your choice. A “Detailed logs on” label appears while enabled. Switching it off saves the current transcript up to that point and stops logging new private text. It leaves earlier entries on disk. Use **Show logs** to find and remove old files in Finder.

Detailed logs are plain text. They can include private speech as text, assistant replies, app messages, typed text, paths, URLs, visible control labels, window information and tool results. GlidePilot filters the configured API key and common credential patterns. Free-form text may still expose sensitive information. Avoid dictating secrets. Do not share logs without reviewing them. The journal does not store raw audio, screenshots or network headers. API tests and startup logs always use standard diagnostics.

- Read `transcript.message` for the conversation. Input is what GlidePilot heard and output is its reply. A pause can split a long message. The first fragment time is `first_ms` for Live.
- Read `panel.message` for status and error text before shortening for display. `backend.message` contains any final assistant text returned by the action model.
- Follow the same `seq` from `tool.received.arguments` to `action.result.message` and `tool.returned.output`. These show the requested steps, local outcome and text returned to the model. Check partial results before retrying an action.
- Use `speaker.setting`, `speaker.open`, `speaker.closed` and `speaker.error` to check audio output separately from microphone input.

## Find the last session

Open **GlidePilot Start.app** to use your saved key. It opens GlidePilot muted. In the main window, open **Settings** with the gear or ⌘,. **Show logs** selects the current attempt in Finder. After reopening the app, sort by Date Modified and look for the latest file with `"mode":"stream"` in its first line. The short ID in the panel matches the end of the filename.

Each press of **Start sharing** or **Settings → Test API** creates a local JSON Lines file in `~/Library/Logs/GlidePilot`. App launches also have their own file for task status and uncaught Python errors. Each line includes the local time, milliseconds from start and build number. If writing fails, the panel shows **Local log unavailable**. Logs are private to your account. GlidePilot prunes them at log creation after seven days or 40 files and stops writing an individual file at 2 MiB for standard logs or 8 MiB for detailed logs.

- Check `preflight.blocked`, `session.error`, `api.error`, `mic.stats` and `media.stats` for permissions, network problems and gaps in audio or video. Packet and frame counts describe local activity. They cannot prove the server received every packet.
- Follow `delegation.created`, `tool.received`, `action.plan` and `action.result`. The sequence number links each tool call to its result. The standard log omits the words of your request, keystrokes, URLs, images, audio and window titles.
- A delivered click means macOS received input. It does not establish that the task succeeded. A failed target check is returned to the model, which can choose a different step.

### Measuring navigation

The journal records `audio.quiet` after about 240 ms below a volume threshold. Subtract `delay_ms` from its timestamp for an approximate last loud packet. Noise and quiet speech can skew this estimate. It never controls actions. `last_input_ms` on `delegation.created` measures time since the latest incoming speech fragment. `navigation.first_tool`, `navigation.first_input` and `navigation.end` measure from delegation to the first tool, first posted input and terminal task call. Local first-input timing starts at final recognition. Application launches may have no posted input event. `navigation.gap` includes transport, remote processing and any other delay until the next call. These events cannot prove visible success.

Run the following from the GlidePilot source subdirectory, replacing the journal filenames with your samples.

```sh
python navigation_timings.py baseline.jsonl candidate.jsonl
python -m unittest discover -s tests -p test_navigation.py
PYTHONPATH=. python tests/navigation_speech.py
```

The first command reports aggregates per file without printing session content. The speech check requires the optional model and macOS Samantha. It uses synthesized audio with no microphone or desktop input. Final decode time excludes speaking, endpoint detection and input delivery.

For a controlled model comparison, use the menu or set `GLIDEPILOT_ACTION_MODEL` for a temporary launch override. The override takes priority over the saved choice. Live still uses `gpt-live-1.2`. If the project cannot access the selected intelligence model, choose another model while muted. Only an explicit missing-model rejection for a custom launch override can retry Luna once during negotiation. Exclude runs with `model.fallback` from a comparison. No retry occurs for a timeout or a live task. Live tests cost money and share all displays.

Repeat the same disposable browsing tasks under each setting with the same windows and microphone. Compare first input, inter-call medians, tool and inspection counts, and task time. Separately check successful outcomes, wrong targets, interruptions and retries. A model-reported finish is not independent verification.

The following sections describe separate older snapshot and local voice workflows available under Settings. They do not handle Live API control.

## Legacy snapshot and local voice mode

Open **Settings → ChatGPT and local voice**. The compact panel opens muted. Select **Live** to begin. Bring the app you want to use to the front. Speak naturally. There is no wake phrase. Try “Open up YouTube” followed by “Play the Doomsday movie review”, or ask about a document you have open. Use **Mute** or **End live** to end listening and cancel pending work. **Stop** cancels the current task and keeps listening. Double Escape also stops a running task.

While Live is enabled, nearby voices can trigger actions. The microphone runs locally. For general requests, GlidePilot sends the interpreted task and front-window images to ChatGPT via Codex, including newly selected apps. Each step uses a new screenshot and model request. Close private windows first. This consumes subscription quota. Live mode executes requested actions directly. Automatic decisions can be wrong.

Starting to speak while a model request is pending pauses it. A new direction uses a fresh view. Moving the pointer or typing during planning can pause the task too. Say “Resume” to continue. The compact view has a Stop button. Expand to review screenshots. The regular **Listen** button uses the local speech workflow. Permissions are under **Expand → Permissions**.

### Playback tests

- The source test tests/native_files.py builds a disposable receipt viewer, searches for and copies the app, then checks that macOS actually launched it and delivered a local note. It requires the Apple command line developer tools. No API call is made.

The bundle executable accepts `--check-video-grid`. It uses the real ChatGPT subscription with two synthetic screen images and a simulated video player. It replays a speech transcript without opening the mic.
- The separate --check-youtube test opens real YouTube results in Safari. It replays the previously recognized headset text and provides the earlier channel choice as context. ChatGPT via Codex identifies the visible result and channel, which must match a public link from that test session verified through YouTube oEmbed. The model cannot supply a URL or click. GlidePilot opens the validated link and checks motion in three captures of the video. The test sends a crop of the results and a sequence of player crops to ChatGPT, and the query and public video IDs to YouTube. It can change watch history. Use with private content out of view. The test uses screen recording and does not require microphone or input control. When Accessibility is available, the browser address must agree with the expected page. When URL information is unavailable, this limited test relies on a requested Safari navigation, Safari process identity, a stable window ID and bounds, and an exact page title match. This fallback never authorizes pointer or keyboard input.
- The original Live mode uses discrete speech turns and still images. It can miss speech or a title and can take several seconds per model action.

## Voice and screen context

On YouTube in Safari, say **“Play the Doomsday movie review”** or **“Play the second video.”** GlidePilot reads visible video links locally through macOS Accessibility. It compares spoken names, similar sounds and requested formats against titles, then checks the page and selection again. A clear match opens its YouTube watch link directly in Safari. YouTube may show an ad or require you to start playback. No screenshot goes to ChatGPT for this shortcut.

When two titles seem equally likely, answer with a title or position within 30 seconds. When no title matches a specific playback request, GlidePilot can send the recognized search terms to YouTube and check the results. A short answer to “Which video?” only selects from the current page. If Safari does not expose the page, you can use the normal shared-window workflow. This shortcut requires YouTube in the foreground or a request that names YouTube. Use **Stop** or **Mute** to cancel a pending lookup.

When you start a task, the selected provider receives the target app name, request, recent context and window image. **Act on requests without step prompts** is on by default for real targets. Clear this option in Model settings for manual review outside Live. Demo uses manual review by default.

## Start on Apple Silicon

1. Open **GlidePilot.app**. The local build includes Python 3.12, Tk, Pillow and PyObjC. The scripted offline Documents demo needs no API key or desktop permissions. The separate Demo mode recording test needs screen recording access. The app is signed locally and has no Apple notarization. If a downloaded copy is blocked, use the source instructions below.
2. To try the offline demo, select Demo in Model settings, enter a sample task and click **Start**. The simulated Documents window highlights a sample document. Check the red target and click **Approve**. Wait for **DONE**. You can also try **Reject**, edit the task, then click **Redirect** to request a new proposal. The demo always follows a scripted sequence.
3. Open **Model settings** for a real provider. **Done** retains your choices for this app session. Changing routes clears the key, resets the model and returns to Review mode. No credentials or route choices are saved on exit.
4. Use **Test vision** before granting screen access. It sends a generated image of three colored squares and a short task through the chosen model. The test excludes your screen, actual task and history. It costs one model request and requires a valid completion with the correct colors in order. A pass does not guarantee accurate desktop navigation.

## Run from source on a Mac

1. Use a checkout containing `MAC_BUILD = 75` in `GlidePilot/app_version.py`. Open the inner `GlidePilot` folder containing `Launch.command`.
2. Use Python 3.12 **with Tk** for this checkout. The macOS installer from https://www.python.org/downloads/macos/ normally includes Tk. If you use Homebrew, install a Python version and its matching `python-tk` package (for example `brew install python@3.12 python-tk@3.12`).
3. In Terminal, run the launcher from that folder.

   ```bash
   GLIDEPILOT_PYTHON=python3.12 bash Launch.command
   ```

   The launcher creates a local virtual environment and installs the dependencies in `requirements.txt`. It changes no system security settings. After setup, running the same launcher reuses the environment.
4. The app opens muted. For a local rehearsal choose **Session → Test demo recording…**. It requires screen recording access. For Live, enter your own API key in Settings.

### Enable real control

- In **Model settings**, choose a live route and click **Done**. Select **Permissions** and grant Screen & System Audio Recording / Screen Recording and Accessibility in macOS System Settings → Privacy & Security. Depending on how Python was installed and started, macOS may list Terminal, Python, or the launcher identity. Grant permissions only to the intended executable and restart GlidePilot (or Terminal if needed). Do not turn off SIP or Gatekeeper.
- Open a non-sensitive test app on **either display**, such as TextEdit with a blank document.
- Click **Choose target**, switch to the app within 3 seconds, wait for the dashboard to return, then enter a small task. For instance: “In this blank TextEdit document, type Hello from GlidePilot.”
- Direct mode runs steps immediately. A changed screenshot can cause GlidePilot to discard a stale action and observe again.
- Use **Compact view** to watch your actual desktop behind a small floating status panel. Expand it to review a proposed action against its screenshot.
- Use **Stop**, or double Escape in rapid succession (global stop polling is best-effort on macOS; keep the Stop button within reach). Use **Redirect** to supply an updated direction or answer a question. Stop does not undo actions already performed or retract data already sent.
- If the macOS permission check fails despite your settings, restart the launching app. Screen capture runs through Apple's `screencapture` utility and native input uses Quartz. macOS permission attribution varies by launch method. Do not approve permissions for unidentified binaries.

## Providers

| Route | Authentication | Billing / use |
|---|---|---|
| ChatGPT via Codex | Codex CLI signed in with ChatGPT | Codex usage on the signed-in plan. No API key fallback. |
| Claude subscription (CLI) | Existing login to Anthropic's installed Claude Code | Subscription limits; no OAuth tokens copied or extracted. See constraints below. |
| LM Studio (local) and Ollama (local) | Local model server, optional key | Uses a loopback server. Verify that the selected model runs locally. |
| LM Studio / Ollama / OpenAI-compatible | Locally running server; optional endpoint-specific key | Local inference can run without a paid API or cloud account. A hosted compatible endpoint has its own terms and billing. |
| Anthropic API | `ANTHROPIC_API_KEY` or in-memory field | API billing; eligible linked plan credits may apply. |
| Google Gemini API | `GEMINI_API_KEY` or in-memory field | AI Studio API quota / billing. |
| OpenAI API | `OPENAI_API_KEY` or in-memory field | API billing separate from ChatGPT subscription. |
| Demo | None | Offline simulated desktop. |

Do not reuse the password you use for a chat subscription as an API key. The selected model must support vision/image input and structured output through its specific interface. Model IDs are intentionally configurable rather than hard-coded to a release that may change.

### Use your ChatGPT subscription

Open **Model settings**, select **ChatGPT via Codex**, leave the model blank for the CLI default and choose **Test vision**. The app uses the official Codex CLI and checks the sign-in method before sharing a generated test image. If needed, sign in to ChatGPT using Codex first. The separate **OpenAI API** route uses API billing.

The adapter uses a temporary working directory and an ephemeral read-only request per image. It disables shell, browser, computer control and plugin features, and rejects unexpected tool events. The CLI handles authentication. A live task shares a front-window screenshot at each model step and consumes Codex usage. Do not run tasks with sensitive content visible.

To launch the Mac bundle directly into one live subscription check, run `GlidePilot.app/Contents/MacOS/GlidePilot --check-chatgpt`. This flag sends the generated test automatically. Normal launch starts in Demo. See [Codex authentication](https://developers.openai.com/codex/auth/) and [non-interactive mode](https://developers.openai.com/codex/noninteractive/).

### Claude Max / Claude Code

Install or update Claude Code using its official instructions: https://code.claude.com/docs/en/quickstart. In Terminal run `claude` and complete the normal login to your Claude plan. Then run `claude --version`. No app-specific subscription secret or account password is needed.

Choose **Claude subscription (CLI)**, model alias `sonnet` (or another available vision-capable alias) and start a task. The adapter launches a fresh restricted, noninteractive `claude -p` process per observation; it sends a JSON multimodal user message with the screenshot and task, not a request to use its filesystem or tools. All built-in tools and MCP servers are disabled, normal customizations are disabled, Chrome integration and CLI session persistence are off. Enterprise managed settings may still apply. The application strips common environment-variable API credentials and custom Anthropic service overrides in the child process. Verify the CLI is signed in to the intended plan and confirm usage in your Claude account.

Check [Claude Code CLI options](https://code.claude.com/docs/en/cli-reference) and [Claude plan usage](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) before use. The CLI is installed separately. Use **Test vision** to check your CLI version, login and image support. The adapter fails if the required restricted flags are unavailable.

### Local vision models

1. Start a model server on this Mac and make a vision model available. The app does not download a model.
2. Choose **LM Studio (local)** for the [LM Studio API](https://lmstudio.ai/docs/developer/openai-compat) on port 1234 or **Ollama (local)** for the [Ollama vision API](https://docs.ollama.com/capabilities/vision) on port 11434. Adjust the port if needed.
3. Click **Find models**, choose a vision model from the list or enter its ID manually, then run **Test vision**. Model discovery lists text-only models too. The local routes restrict connections to loopback and disable proxies and redirects. The server can still forward data to another machine or a cloud service. Check its settings before sharing screenshots.
4. Use the combined OpenAI-compatible route for a custom HTTPS endpoint or a compatible local server. The official API routes use fixed destinations. No automatic provider switching occurs when quota runs out.

### Voice and guidance

GlidePilot opens muted. Click **Muted · Listen** or use **⌘⇧V** in GlidePilot. The microphone stays on until you mute or quit. No wake word. English speech recognition runs on this Mac without saving microphone audio. Anyone within earshot can issue commands. Keep passwords out of dictation and mute during private conversations.

With ChatGPT via Codex selected, try one sentence at a time. The recognizer keeps up to 350 ms of additional sound before speech in memory to reduce clipped first syllables. On the Soundcore headset, “Can you please open up YouTube?” worked when “Open YouTube” was missed.

For a window question, try “Please read the note in TextEdit.” With direct actions enabled, the front window and question go to ChatGPT immediately. Keep private windows closed.

- **“Open up YouTube.”** Opens YouTube in Safari. Other supported destinations include Google, Google Maps, Gmail, Wikipedia, GitHub, YouTube Music and ChatGPT. These requests open the site directly and share no window with ChatGPT.
- **“Open TextEdit.”** Launches the app. Common other apps include Safari, Notes, Finder and Calendar.
- **“Open TextEdit and write green apple.”** Creates a separate temporary note and opens it in TextEdit. Use Save As to keep it. The current implementation normalizes dictation to lowercase.
- **“In Safari, enter green apple in the note and click preview.”** Uses the front Safari window and acts on the request.
- In the optional manual review workflow, use **“Yes”** or **“No”** to review a proposal.
- **“Stop”** or double Escape stops a task. **“Mute microphone”** ends listening. Muting leaves a running Review task active. **Spoken replies** is optional. Drafts never speak a reminder.

Direct actions match a limited set of destinations and request patterns. Unsupported speech may appear as a caption or draft. Recognition is imperfect. Voice-started ChatGPT tasks default to direct actions. Opening a named app or website does not need Accessibility or screen recording permission. ChatGPT window tasks need both permissions.

Speech uses NVIDIA [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), converted to ONNX and quantized to int8 by the [sherpa-onnx project](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models). The source release excludes model weights. See the [speech asset notes](../THIRD_PARTY.md). [Silero VAD](https://github.com/snakers4/silero-vad) detects speech locally. Its license is in speech_model/silero.LICENSE.

Run `GlidePilot.app/Contents/MacOS/GlidePilot --voice-test` for a local test using synthesized speech and simulated desktop targets. It never opens the microphone.


- The `point` action moves the mouse to a proposed location without clicking. The screenshot preview marks the proposed location. A persistent native annotation layer and drawing on other apps are not implemented yet.

## Review mode, continuous mode and privacy

- Direct mode is on by default for real apps. The offline demo and optional manual review workflow retain review controls. Nearby speech, recognition errors and misleading screen content can cause unintended actions. Stay present and use Stop to interrupt.
- Every step is constrained to one whitelisted JSON action; there is no model-facing terminal, shell, AppleScript, arbitrary file I/O, or executable code tool. An untrusted screenshot must not alter the human's task. Validation rejects unknown action kinds/fields, out-of-range targets, malformed keys and control characters in typed text.
- Use **Choose target** to explicitly select the app for a live session. If an action switches to another app and the change is detected, the session stops. A fresh screenshot is captured before execution and compared against the original; a changed foreground application changes the target identity and blocks execution. Image-difference thresholds are heuristic, not a proof that an action is safe. Be ready to stop.
- No unattended or scheduled use. Do not operate on production systems, customer data, administrator settings, financial/payment accounts, or sensitive personal/identity information with this experimental build. Use a test account, test documents, and no sensitive open windows.
- Screenshot routes capture the selected app’s front window on either display. This can include areas under other windows. The model sees screenshot and task text; cloud routes receive them externally. Temporary PNG captures are removed, screenshots otherwise stay in application memory and are not exported automatically. Exported audit logs contain reasons and completion messages, which can themselves contain private information. The app generally masks typed values in action history, but they may be visible in screenshots or model-generated reasons.
- No API keys in on-disk app configuration. You can enter the key in memory or use provider environment variables. Provider usage still follows provider data retention and billing settings.
- A cancelled in-flight HTTP request may continue at the provider until it completes; the local supervisor ignores its stale output. Each route has a bounded model-step limit and timeouts. A completed input event cannot be undone automatically.

## Architecture

```
Human / Dictation --> Tk supervisor and review controls
                         |
   Capture front window using macOS screencapture
                         v
                selected vision provider
                         |
               one JSON visual proposal
                         v
     strict action parser + approval policy + stale check
                         |
     Quartz bounded desktop input (or no-op demo)
                         |
               capture again / verify visually
```

- `app.py`: native desktop UI and task loop; all Tk updates on the GUI thread.
- `core.py`: strict proposal protocol, prompt, approval policy and coordinate mapping.
- `desktop.py`: multi-display window capture, native mouse/keyboard, focus and screen comparison, offline demo.
- `providers.py`: Claude CLI and HTTP vision adapters.
- `tests/`: validation, coordinate mapping, cancellation, screenshot comparison, mocked API shapes, simulated CLI authentication and cancellation.

- `vision_check.py` builds a randomized image and checks the actual action protocol.
- `macos/` contains the native launcher and bundle builder.

## Verification

Run the following in the source directory with dependencies installed and a graphical login for the second test.

```bash
python3 tests/make_fixtures.py
python3 -m unittest discover -s tests
python3 tests/gui_smoke.py
```

The first suite covers the action policy, frame checks, simulated Claude process and loopback HTTP adapters. The GUI test exercises the demo, approval and rejection controls, redirection, stopping, the step limit, compact view and model selection. Run `GlidePilot.app/Contents/MacOS/GlidePilot --smoke-test` to repeat this inside the bundle.

## Rebuild the Apple Silicon app

Use an ARM64 python-build-standalone CPython 3.12 install-only tree with Tk and the packages from requirements.txt installed in its site-packages. Run the builder with a Python that has Pillow and an available C compiler. Supply an empty destination directory.

```bash
python3 tests/make_fixtures.py
python3 macos/build.py /path/to/standalone/python /path/to/destination
```

Build 75 targets Apple Silicon macOS 14 and newer. The tested local build reused an existing standalone runtime and compiled its entry point with Clang. A new build has its own signature. The optional launcher must be pinned to the verified app signature before use. Only test native clicks and typing on non-sensitive content. This is experimental software.

## Isolated desktop check on macOS

Run `GlidePilot.app/Contents/MacOS/GlidePilot --desktop-check` to start a live five-request test using your Codex sign-in. It opens the bundled GlidePilot Test Pad and asks for permission to control that helper. On macOS 27.3, check Privacy & Security → System & App Protection Override. Select only the test pad where available. Normal sessions still require screen recording. The check sends only images of the test form. It permits three specific click targets and a fixed test phrase, with every action restricted to the helper process. Closing the helper or switching focus interrupts the check. It writes a private results.txt under a temporary gp-report- folder.

With per-app control, single clicks use the native Accessibility control at the proposed point. Text input uses Quartz keyboard events sent to the approved process. Pointer movement, scrolling, double-click and right-click are unavailable in this mode.

## Displays and window changes

Choose the app with its intended window in front on either screen. GlidePilot captures that window by its macOS window number. With separate Spaces enabled, the app stops an interactive session before sharing or clicking a window that crosses a screen edge. Move the entire window onto one screen before restarting. With a shared desktop, GlidePilot checks the visible pixels at each spanning-window click and stops if it cannot confirm a match. Controls outside the window, such as the menu bar and separate popovers, are outside the image. A new window opened by the same app can become the front window at the next observation. Moving the window or changing screen geometry invalidates pending input. Keep all controls visible and check the preview before approving.

## Live Safari and TextEdit checks on macOS

The signed-in ChatGPT via Codex route is required. These opt-in checks post real clicks and keyboard events. Only run them on a disposable copy of the bundled test document and the locally served fixture. They use the regular input driver and a restricted, cropped window capture. Interactive sessions capture the entire target window. Keep private content out of that window.

Use the application bundle itself with Launch Services. From the directory containing GlidePilot.app, run `open -n "$PWD/GlidePilot.app" --args --check-permissions`. The temporary directory named gp-apps-* under $TMPDIR contains results.txt. For a live check, macOS must report screen access and full control for this build. A locally signed rebuild can require new grants in System Settings.

- For Safari, from GlidePilot/tests/fixtures, run `python3 serve.py`. In a separate Safari window, open http://127.0.0.1:49274/check. From the bundle directory run `open -n "$PWD/GlidePilot.app" --args --check-safari`. Stop the local server when finished.
- For TextEdit, copy the provided RTF to a temporary directory under its original filename, then open that copy. From the bundle directory run `open -n "$PWD/GlidePilot.app" --args --check-textedit`.
- Keep the target window clear. Switching focus, covering the point or changing the test content can interrupt the check. The driver checks a full-display macOS Dock layer against the actual control or a local pixel comparison before allowing a click. Other covering windows still block input. Results and test crops are stored under a new gp-apps-* directory in the private temporary folder.

### Spanning-window checks

For two side-by-side displays, use the disposable fixtures described above and replace the single-screen flags with `--span-safari` and `--span-textedit`. These two diagnostics never dispatch pointer or keyboard events. They reposition the test fixture only. Normal sessions do not reposition windows.

With separate Spaces enabled, the two spanning checks automatically use a no-input diagnostic. Each check positions its disposable window, verifies that normal window capture is blocked, sends only a test crop via ChatGPT and passes the proposed hidden click to the production guard. There is no event delivery in this branch. The underlying screen comparison is local and never written to the test log as an image. Use only the supplied fixtures.

## Audio diagnostics and voice integration

Microphone capture has a bounded buffer separate from recognition. Idle gaps are silent. If a gap breaks a recognized phrase, GlidePilot discards that fragment and shows a brief retry prompt. A device that stops sending samples produces a separate error.

- Run the app via Launch Services with `--mic-test` to request microphone access and test for 18 seconds. This diagnostic speaks “Status” after 12 seconds. It never executes commands and only logs aggregate counts and whether the test word was recognized in a private gp-mic-* temporary folder.
- With the disposable local Safari page or a fresh copy of GlidePilot TextEdit Voice 731.rtf in front, use `--voice-safari` or `--voice-textedit` respectively. These opt-in tests synthesize speech locally, select the running app, request “enter blue sky”, start, confirm sharing and approve the test steps. They use ChatGPT via Codex and perform real input. Only the test crop, test instructions and action history are shared. They use the restricted test driver in place of the interactive observation loop. The tests do not take commands from the room.
- A locally signed version may need fresh macOS permissions even if an older copy was allowed. A future build may require authorization again.

# Launching with a saved API key

Open **GlidePilot Start.app** in the 0.11.3 folder. You can drag that launcher to your Dock. Keep it beside the original GlidePilot.app. Launching GlidePilot.app directly skips the saved key.

The first save puts the key into the local Keychain under **GlidePilot OpenAI API key** and restarts 0.11.3. Later launches set OPENAI_API_KEY for a new instance of the verified 0.11.3 build. Child processes may inherit this variable. The launcher does not set a Mac-wide login variable or start a paid session. If you opened the bare app first, quit it before opening the launcher.

To replace or forget the key, hold Option while opening GlidePilot Start until the management prompt appears. Removing the Keychain entry does not revoke the API key. Quit open copies of GlidePilot to clear their in-memory values.
