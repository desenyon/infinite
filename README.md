# Infinite

A computer-use runtime built to spend as few model tokens as possible, on any model: Claude,
OpenAI, or open weights through any OpenAI-compatible server (Ollama, vLLM, LM Studio, OpenRouter).
It drives the shell, files, native macOS apps and the browser as **text**. Pixels are the last resort.

OpenAI's Skydive speeds up screen-driven control with live video. Infinite asks the model to look
at the screen as little as possible:

| | screenshot/video agents | Infinite |
|---|---|---|
| UI observation | image, ~1.1–1.7k tok each | AX tree / aria outline with ids (Calculator: 213 tok); re-observation = diff (11 tok) |
| Action | `click(x, y)` with JSON tool call | `ax press #9`, `web click button "Sign up"`, `$ cmd`; one line each, batched |
| Effect check | new screenshot | diff of what changed, returned with the action (35–65 tok) |
| CLI work | type into a terminal window | persistent bash, compressed output (`ps aux`: 101k → 981 tok) |
| Latency | one action per round trip | streamed: commands run while the model is still typing |
| Failed step | the model finishes its whole reply | stream cut at the failure: later output never billed |
| Repeat task | full re-run | cached trajectory replay, 0 tokens |
| Models | one vendor | any; no native tool calling required |
| Other agents | — | MCP server: Claude Code / Codex / Cursor get the same tools as one `run` tool |

It ships as a native Mac app: press **⌥Space** anywhere, type or hold to talk, and watch it work.

- **Command bar** (⌥Space): a floating glass panel that never steals focus while the agent types into
  your apps. Each step streams in live, showing the commands, compressed output, tokens per call,
  cache share and what was kept out of context.
- **Voice**: hold ⌥Space and speak; release to run. On-device speech recognition where the Mac supports it.
- **Live HUD**: once you hide the panel, a pill at the top of the screen shows the step, the command
  being written, tokens and a stop button.
- **On-screen targets**: a glow outlines the exact element the agent presses or edits, taken from its
  accessibility frame. Your cursor is never moved. The HUD and overlay are excluded from screen
  capture, so they never end up in the agent's own observations.
- **Auto / Confirm**: run autonomously, or approve every command that changes something. Risky
  commands always ask first. Questions from the agent appear as reply cards.
- **Any model**: Anthropic, OpenAI, OpenRouter, Ollama, LM Studio, vLLM, or the offline demo. Keys
  live in the Keychain.

How the savings work, module by module: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Pricing research,
measurements and the decisions behind them: [docs/RESEARCH.md](docs/RESEARCH.md).

## Install

```bash
uv venv && uv pip install -e '.[macos,web]'
```

```bash
.venv/bin/playwright install chromium
```

macOS: grant Accessibility (and Screen Recording for `screen` tools) to your terminal in
System Settings › Privacy & Security.

## Mac app

```bash
app/build.sh --install
```

```bash
open ~/Applications/Infinite.app
```

It needs Swift 5.10+ (the Command Line Tools are enough). The app runs the Python backend
(`infinite host`, JSON lines over stdio, no ports) from this checkout's `.venv`. Set a different
backend with `INFINITE_BIN` at build time or in Settings. Grant Accessibility to **Infinite.app** when
it asks. Click the ∞ in the menu bar to open the bar; right-click it for the token dashboard, settings
and quit. Hooks for recording and checks: `--show`, `--run demo`, `--pace 0.08`, `--hud`,
`--capturable`, `--overlay-test`, `--settings`.

## Use

```bash
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY, or run Ollama
```

```bash
infinite run "find the 5 largest files under ~/Downloads and move them to ~/Archive"
```

```bash
infinite run -p ollama -m qwen3:14b "what is using port 8080? kill it"
```

```bash
infinite run -p openai -m gpt-5 -t ax "In Notes, create a note titled Groceries with eggs and milk"
```

In a terminal, runs show a live view: each command streams in and gets a spinner, then a result with
`sent ← raw` token counts. A status bar eases between values to show context use against the budget,
cache-hit rate, output tokens, observation savings and cost. When stdout is not a terminal (or with
`--plain`), output is plain lines. `--cache-ttl 1h` keeps Anthropic's cache warm across long approval
waits.

No API key? Watch the full loop. The model is scripted, but every command really runs:

```bash
infinite demo
```

Live dashboard of every run: per-call token bars, the command timeline with outputs, trajectories,
and a composer that starts runs:

```bash
infinite ui
```

No model needed:

```bash
infinite exec 'ax open Calculator
ax find 7
ax press #9'
```

```bash
infinite observe ax Finder      # what the model would see, plus token cost vs a screenshot
```

```bash
infinite prompt                 # full system prompt (~500 tok) and per-toolset doc cost
```

```bash
infinite bench                  # measure compression + UI observation costs on this machine
```

```bash
infinite runs                   # token reports of past runs (.infinite/runs/*.jsonl)
```

```bash
infinite macro ls               # cached trajectories; `macro run NAME k=v` replays with params
```

### As an MCP server for other agents

```bash
claude mcp add infinite -- "$PWD/.venv/bin/infinite" mcp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.infinite]
command = "/abs/path/.venv/bin/infinite"
args = ["mcp"]
```

`INFINITE_TOOLSETS=ax,web` preloads toolsets. `INFINITE_YOLO=1` allows commands that match the
risky-command policy (denied by default over MCP).

## Protocol

The model replies with commands only, one per line, and can send many per turn:

```
$ git status --porcelain
grep "def parse" -g '*.py'
read src/infinite/dsl.py 40:80
edit src/infinite/dsl.py <<E
 def parse(text, commands):
-    lines = text.split("\n")
+    lines = text.replace("\r\n", "\n").split("\n")
E
ax press #12
web click button "Sign up"
done fixed CRLF parsing
```

Results come back as `[1] …`, `[2 ✗] …`. A failure stops the batch. Prose and `#` notes are
dropped from history, so they are paid for once.

| Toolset | Loaded | Commands |
|---|---|---|
| shell | always | `$ CMD` (persistent bash, quiet env, timeouts, risky-command guard) |
| fs | always | `read PATH [A:B]`, `grep`, `ls`, `write PATH <<E`, `edit PATH <<E` (diff-lite) |
| ax | `use ax` or first call | `apps open tree find press set focus type key menu` |
| web | `use web` or first call | `open snap click fill press text eval back` (`INFINITE_CDP` attaches to your Chrome) |
| screen | `use screen` or first call | `ocr` (text + coords), `shot` (downscaled image), `click X Y` |

## Providers

`-p anthropic|openai|ollama|lmstudio|vllm|openrouter`, `-m MODEL`, `--base-url URL` for anything
else that speaks Chat Completions. Defaults come from `INFINITE_<PROVIDER>_MODEL`. Anthropic runs use
explicit cache breakpoints. History only grows between compaction sweeps, so OpenAI and local
servers also reuse the cached prefix.

## Layout

```
src/infinite/
  agent.py      loop: macro replay → render → complete → parse → execute batch → compact
  dsl.py        line protocol parser (heredocs, ```sh fences, notes)
  compress.py   ANSI/CR stripping, run collapsing, salient head/tail, JSON outlining, quiet env
  diff.py       outline diffs
  history.py    cache-aware compaction (supersede, trim, fold into progress log)
  ledger.py     JSONL token accounting
  macros.py     trajectory cache with stable locators and {params}
  providers/    anthropic, openai-compatible, fake
  tools/        shell, fs, ax_macos, web, screen (+ registry with lazy toolsets)
  mcp.py        MCP stdio server
  host.py       JSON-lines agent host for native front ends (approvals, ask, stop, targets)
  tui.py        live terminal UI
  ui/           dashboard: server.py (SSE, token + Host checks) and index.html (no build step)
  pricing.py    $/MTok table for Claude 4.x/5.x, INFINITE_PRICE override
  demo.py       scripted session against a generated workspace
  bench.py      local token benchmark
tests/          44 tests (pytest)
app/            native macOS app (SwiftPM, AppKit + SwiftUI)
  Sources/Infinite/
    App.swift          menu bar item, ⌥Space hotkey (tap = panel, hold = voice), lifecycle
    HostProcess.swift  owns `infinite host`; login-shell env so PATH and keys resolve
    Model.swift        observable run state built from host events
    PanelView.swift    command bar: input, live timeline, approval/ask/final cards, token meter
    Windows.swift      glass panels, HUD pill, click-through capture-excluded target overlay
    System.swift       Carbon hotkey, on-device speech, Keychain, permission prompts
    SettingsView.swift providers, keys, models, mode, folder, permissions
  build.sh             builds and ad-hoc-signs Infinite.app (icon rendered by scripts/make-icon.swift)
```
