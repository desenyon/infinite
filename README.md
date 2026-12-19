# Infinite

A voice-first Mac assistant with a local agent runtime. Ask for an outcome, inspect the proposed changes and check the result. The same Python registry serves the Swift app, terminal, dashboard and MCP.

**Native** is the default for new Mac users. It handles a small set of exact requests on device. Choose a model for open-ended tasks. Even with a model selected, known requests take the direct path before inference.

## Try a local task

Use a uv-managed Python on Apple Silicon for the bundled build.

~~~sh
uv python install 3.13
uv sync --locked --managed-python --python 3.13 --extra macos --extra web
.venv/bin/infinite run -p native 'count lines in README.md'
.venv/bin/infinite run -p native --follow 'list files .'
~~~

Pick a returned file handle and type `object @1 lines`, substituting that handle. A handle belongs to one session. A changed file requires another listing. To make a new copy without replacing an existing file, use `copy README.md to ./readme-copy.md`. Directories return up to 50 visible regular files per page. Ask for “the next page of files” to continue.

~~~sh
.venv/bin/python -m playwright install chromium
bash app/build.sh
.venv/bin/python app/scripts/smoke.py app/build/Infinite.app
open app/build/Infinite.app
~~~

Chromium is optional and installed separately. The local build bundles Python and locked wheels. It is ad hoc signed for development. Set `INFINITE_BIN` at build time for an external backend. Use ⌥Space for the command bar. Hold it for voice. Settings controls accounts, keys, models, window context and review mode. Leave window sharing off to avoid adding the active app to model prompts automatically.

## Say “Hey Infinite”

One Infinite app owns the microphone and notch. Click the infinity in the notch to speak. Click the window stack to open sessions and tucked windows. The stack count shows tucked items when present, otherwise it shows the number of sessions when several are open. The loop and transcript appear during a request. Drag the active loop to adjust its position. Build with a macOS 26 or newer SDK. Select **Hey Infinite** in the session list, turn on **Hey Infinite** under Voice, and grant Infinite microphone access. Hands-free requires macOS 26+ with installed English speech assets. The microphone symbol indicates active listening. Select **Mute** or say “Hey Infinite, stop listening” to turn it off. Background recognition runs on this Mac, uses energy and consumes no model quota. Anyone nearby can trigger the wake phrase.

- Say “Hey Infinite, show me my sessions”, “new Infinite”, “switch to Infinite two”, “compress my windows”, “pull out”, “open settings”, “stop task” or “cancel”. Repeat the wake phrase for each command. These controls run locally. Compress opens the picker so you can choose windows before anything moves.
- Try “Hey Infinite, open Chrome and find my LinkedIn.” Infinite opens the LinkedIn self-profile shortcut in a new regular Chrome tab after review or with hands-off navigation enabled. Infinite checks where that tab landed. This shortcut uses no model or pointer. macOS may request Automation access to Google Chrome. You may need to sign in to LinkedIn yourself.
- A spoken task shows a short question or answer in the floating label. Click ↗ for details. When busy, **+** starts the new request in a separate Infinite. Say “Hey Infinite, in a new Infinite, open Chrome” to start one directly. Dismiss or wait 15 seconds to discard the offer. Voice never approves an action.
- **Speak** takes one command without enabling hands-free. Hold ⌥ Space to send on release. Tap it to type and press ⌘ R for recent tasks. The mic inside the keyboard panel dictates a draft for review. Older supported Macs need on-device dictation and Speech Recognition permission for manual speech.
- After “Hey Infinite” or **Speak**, just speak and pause. **Automatic** waits for quiet and a stable transcript, with longer pauses for unfinished phrases. Click the pencil to edit, × to discard, or ↑ to finish early. The Voice settings also offer **After 4 seconds** and **Until I send**. Exact local controls can run immediately. The selected provider can use its quota on submission.
- **Quick dictation** is the default. Try **Long-form speech** for conversational requests. Infinite uses the other local recognizer if your preferred assets are unavailable. Voice requests use Confirm mode with a separate setting for direct navigation. They disable pointer and code and omit automatic window sharing. Check the waiting row to review a change. Switching between spoken submissions and keyboard tasks starts a fresh conversation context. Typed drafts stay intact.

[Watch the floating animation](Developer/Previews/Astra.mp4) · [100 upgrades](Developer/100-UPGRADES.md) · [Plan](Developer/PLAN.md) · [Decisions](Developer/ARCHITECTURE.md) · [Verification](Developer/STATUS.md) · [Changelog](Developer/CHANGELOG.md)

## Settings

Say “Hey Infinite, open settings”. Press ⌘1–4 for Voice, Accounts, Models and Agent. Use ⌘N to create an Infinite. The sidebar can collapse. Narrow windows move these controls into a top strip.

- **Voice → Mic check** displays local speech and input levels for up to 20 seconds. It suspends wake detection and never submits a command. Click again to stop. Wake detection resumes if enabled.
- **Voice → Hands-off navigation** skips the in-app prompt for a directly requested supported app launch, Chrome self-profile, single news or web search, or supported initial HTTPS read. Try “Open some news about electric cars”. Visible searches pass the terms to Google in your default browser. Success means macOS accepted the handoff. It does not verify that results loaded. Typed Confirm keeps its prompt. Policy rules and macOS permissions still apply.
- **Agent → Parallel voice requests** can start a separate Infinite for independent launch, list and search commands while the current one is working. Automatic starts stop at three running tasks. Repeated requests and references such as “open it” keep the explicit option. A separate session has its own context and can use your plan.
- **Voice → App location** reveals the running copy in Finder. Development builds are ad hoc signed. After an update macOS may ask for access again.

## Display and window controls

The notch meets the physical top of the screen. On a MacBook with a camera cutout, the controls sit on either side. The notch follows the pointer after it settles on a different screen and stays put while expanded, dragging or capturing speech. Right-click for **Pin to This Display** or **Hide Notch**. Right-click the menu bar infinity to bring it back. The session list opens below the notch. The floating request stays within the usable display. Right-click the menu bar icon and choose **Center Infinite** to restore its position. **+** creates a separate conversation with its own host, graph, approvals and browser. Each numbered row reopens that session. The highlight marks the selection. Blue activity means working, amber needs attention and a checkmark means finished. The square stops only that task. Closing an idle row ends that session. The files, account and Mac are still shared. Give concurrent tasks separate output paths.

The composer collapses when a task starts. To keep it visible, turn on **Settings → Agent → Keep panel open**. Progress and review requests update the floating label locally, with no model polling or routing calls.

Click the minimize icon in a row, choose the items and confirm. **Apps** hides all windows of selected apps. **Windows** identifies each supported window’s display and minimizes only the windows you select. This requires Accessibility. Stage Manager can leave an unhidden app in its strip. If Infinite detects that, **Show** brings the app forward on request. Use **Pull out** to restore the group and return desktop control to that Infinite. Normal quit attempts restoration. After a crash, reopen hidden apps or minimized windows from the Dock.

Only the selected, unparked session can start desktop-dependent commands. File operations, model requests and isolated headless browser work can continue in the background. Desktop commands wait locally. Already running actions can finish. This does not create a separate desktop or guarantee every app will keep running when hidden. The cursor remains off by default.

To install an update, quit Infinite and run `bash app/build.sh --install`. Each successful build replaces the previous development bundle. After installation, `app/build/Infinite.app` links to the installed copy. Reserve `app/build/backlog/` for published releases only. Open `~/Applications/Infinite.app` and use **Settings → Voice → Show in Finder** to identify the running copy. Use **Grant** beside Microphone or Accessibility. Choose Infinite under **System Settings → Privacy & Security → Accessibility**. If needed, add the correct app with **+**. A new ad hoc build may require reauthorization.

[Notch preview and verification](docs/audit/notch.md) · [Implementation plan](docs/superpowers/plans/2026-12-18-notch.md)

## Objects and evidence

| Request | Follow-up | Evidence |
|---|---|---|
| `list files ~/Downloads` | `object @1 copy ./new.txt` | Exclusive destination, content digest and file identity |
| `count lines in "notes today.txt"` | Repeat after editing | Reads current bytes and checks source version |
| `find notes ideas` | `object @1 read` or `object @1 rename "Ideas 2027"` | Current note identity, version and title |
| `find reminders groceries` | `object @1 complete` | Completion flag read back |
| `events 2027-01-01` | `object @1 move 2027-01-08` | Local start and duration read back |

Try “Find the file named invoice-2525.csv” for an exact lookup, or “Show me the next page of files” after listing. Ask “Which of the listed files is largest?” or “Total size of the listed files”. Counts, sizes and rankings refer to the observed page, not the entire folder. A changed file or directory can require a fresh listing. Supported metadata requests use no model calls.

The Apple Events adapters are experimental. Use a test account and disposable data for acceptance. They may request Automation access. Event moves are limited to personal timed events without attendees or recurrence. App changes need interactive approval. Timeouts or partial updates require inspection. There is no transaction across applications.

A verified badge applies to the operation it accompanies. A model answer or a successful process exit alone cannot verify an outcome. Tool results are untrusted input. For explicit requests like `Read notes.txt and return just the deadline`, Infinite can read a small local document before inference. The model sees its numbered contents. Simple questions about one complete document get a text-only answer with no further tool calls. Longer files can require paging. Explicit web navigation can also start before inference. Both paths use the same tool policy as a model command.

## Who pays

| Route | Setup | Usage |
|---|---|---|
| Native | No account | No model calls for supported requests |
| ChatGPT | Settings → Accounts or `infinite login chatgpt` | User-authorized ChatGPT plan limits |
| OpenRouter | Connect or provide `OPENROUTER_API_KEY` | Credits on the selected key |
| OpenAI and Anthropic | Keychain or `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` | API billing |
| Ollama, LM Studio, vLLM | Start the local server | Local compute |
| Claude Code | Add Infinite MCP to that client | External client controls login and billing |

Infinite uses [OpenAI public-client registration](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), [account lifecycle](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) and [Responses streaming](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference). Sign in again after upgrading. The prior `auth.json` remains untouched and unused. New OAuth credentials are stored in an owner-only `connections.json` under `INFINITE_HOME` or `~/.infinite`. Pasted Mac API keys use Keychain. For OpenRouter an explicit key takes precedence over an environment key, then the connected grant. Disconnect a current ChatGPT connection before choosing a different account. Run `infinite accounts` to check local records and `infinite logout chatgpt` to attempt revocation and clear local tokens. See the [live Mac results](docs/audit/live.md) for an end-to-end plan test. The retired GitHub Models preset has been removed.

~~~sh
.venv/bin/infinite run -p chatgpt 'Summarize the design in README.md'
.venv/bin/infinite run -p ollama -m qwen3 'List the largest source modules'
.venv/bin/infinite demo
.venv/bin/infinite ui
.venv/bin/infinite prompt
~~~

The terminal defaults to `INFINITE_PROVIDER` or Anthropic for free-form requests. No automatic switch from a plan to an API key. Use `--cascade MODEL` only to escalate within the selected provider. API budgets reserve estimated prompt and maximum output before a call. Estimates can differ from billing. Set `INFINITE_PRICE` to comma-separated input, cache-write, cache-read and output USD rates per million tokens for an unpriced model. Unknown prices block a requested dollar cap. The Mac API budget excludes ChatGPT. Explicit CLI or policy limits that cannot be enforced block plan inference. Inspect actual provider usage separately.

## External agents

~~~sh
claude mcp add infinite -- "$PWD/.venv/bin/infinite" mcp
~~~

For Codex, edit `~/.codex/config.toml` with Vim and use an absolute executable path.

~~~toml
[mcp_servers.infinite]
command = "/absolute/path/to/Infinite/.venv/bin/infinite"
args = ["mcp"]
~~~

Start with `objects`, passing `kind` and an optional `query`. Use `object` with the returned `ref`, a `verb` and optional `value`. MCP supports reading notes, counting lines and copying files. `run` accepts newline-separated commands for the enabled tools. This grants substantial local authority. Only connect trusted clients.

## Control boundaries

- Native operations use file APIs or fixed Apple Events programs. Browser tasks use strict locators and an isolated headless context by default. Live browser attachment via `INFINITE_CDP` changes that isolation.
- **Pointer access defaults to off.** Enable **Agent → Pointer as a last resort** in Settings or use `infinite run --allow-pointer` in an interactive terminal. Only a fresh, complete `ax find "Label"` miss on the front window can lead immediately to `screen fallback "Label"`. Infinite checks native controls, menus and scripting support, requests approval for local OCR, requires one exact visible label and checks the Accessibility element at that point. One separately reviewed left click must still match the app, process, window, text, position and visibility. A changed target, intervening command or timeout invalidates permission. MCP and replay cannot approve clicks.
- Agents do not have general screenshots or full-screen OCR. Direct human diagnostics such as `infinite observe screen` can capture screen contents. Avoid sensitive screens.
- Shell, terminals, AppleScript, JXA, Shortcut execution and browser JavaScript are off for agents by default. Enable Allow code execution, `--allow-code` or MCP `INFINITE_ALLOW_CODE=1` only for trusted tasks. Direct `infinite exec` and the fixed demo retain code access. Arbitrary code runs with user privileges and can bypass desktop controls. These controls do not provide OS isolation. Use Confirm for unfamiliar work.
- Use `~/.infinite/policy.toml` or `INFINITE_POLICY` for rules. CLI traces default to `./.infinite`, Mac traces to `~/.infinite`. Traces can contain commands, task text and result previews. Manage them as private data. Stop cancels pending work at safe points. Already committed effects remain.
- Automatic trajectory replay is disabled. Explicit `infinite macro run NAME` runs stored commands. Inspect them first.

~~~toml
[commands]
deny = ["git push"]
confirm = ["brew install"]

[apps]
deny = ["Messages", "Mail"]

[limits]
max_steps = 20
~~~

## Validation

~~~sh
.venv/bin/python -m pytest -q -rs --deselect tests/test_script.py::test_clipboard_roundtrip
swift test --package-path app -Xswiftc -plugin-path -Xswiftc "$(dirname "$(xcrun --find swift)")/../lib/swift/host/plugins/testing"
.venv/bin/python -m bench.evaluate
.venv/bin/python bench/audit.py
~~~

The clipboard round-trip overwrites system pasteboard contents. Run it only in a disposable environment. The offline evaluation uses real temporary files and simulated app objects. It cannot measure general desktop accuracy, provider quota or production billing.

See the [Mac receipt preview](docs/audit/native-receipt.png) with synthetic data. Read the [baseline audit](docs/audit/README.md), [delivery plan](docs/superpowers/plans/2026-12-18-infinite.md), [updated probes](docs/audit/native.json) and [fixture outcomes](docs/audit/evaluation.json). The command reference is generated from the current registry with `infinite prompt`.
