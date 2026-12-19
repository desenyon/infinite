<p align="center">
  <img src="docs/media/icon.png" width="112" alt="Infinite icon">
</p>

<h1 align="center">Infinite</h1>

<p align="center">
  <b>A computer-use agent that reads your Mac as text, scripts apps instead of clicking them, and is warm before you press Enter.</b><br>
  Shell, files, native apps, live terminals and the web, on any model: Claude, OpenAI, or open weights on Ollama, vLLM, LM Studio and OpenRouter.
</p>

<p align="center">
  <img src="docs/media/panel-live.png" width="720" alt="The Infinite command bar mid-run: each step shows new, cached and output tokens; a 1.2k-token log read compressed 99.7%; a failed command cut the model's stream early; the next command is still being typed">
</p>

<p align="center">
  <b>36 ms</b> host start · <b>0</b> look-first round trips · <b>99.7%</b> of tool output kept out of context ·
  <b>256 tok</b> to learn the Notes API · <b>98%</b> cached follow-ups · <b>0 tokens</b> for a repeated task <i>or a variant of it</i>
</p>

---

Screen-watching agents (OpenAI's Skydive, screenshot loops) pay for vision on every step: they
look, act, then look again. Infinite moves past the cursor. It drives the shell, files, native apps,
interactive terminals and the browser through their **machine interfaces**: scripting dictionaries,
accessibility trees, PTYs, aria snapshots and CLIs. A cursor click is the last resort. All of its
design goes into making every model call **shorter, rarer, earlier and cheaper**.

## Why it's fast

### 1 · It acts before it looks
Press **⌥Space** and Infinite reads the app you were in through accessibility: the window title, the
open document or URL, and, when the task says *this*, *selected*, *the page* or names the app, the
selection and a compact outline with ids. That goes out **with the task**, so the first model call
acts instead of looking. Reading Finder takes **136 ms** and **10–105 tokens**. A screenshot
round trip costs about 1.5k tokens and a full model turn.

### 2 · The model is warm before you press Enter
Your first keystroke builds the run, reads the app and warms the model in the background:
- **Anthropic:** the system prompt goes into the prefix cache with a 1-token call, so the first real
  call reads it at 0.05× the input rate. The warm-up roughly pays for itself.
- **Ollama, LM Studio, vLLM:** the model and its KV prefix load now. Ollama cold loads take seconds.
- **Hosted OpenAI-compatible APIs:** the TLS connection opens and stays open for 240 s.

The agent process is up **36 ms** after launch and doesn't wait on your login shell.

### 3 · Commands run while the model is still typing
The reply is streamed and parsed line by line. Each command executes the moment its line is
complete, so tool latency overlaps generation. When a command fails, the stream is **cut on the
spot**: the model stops generating commands that would never run, and they are never billed (step 3
above).

### 4 · Observations are tiny, and second looks are diffs
| What the model sees | Screenshot agent | Infinite |
|---|---|---|
| Calculator UI | ~1.5k-token image | 213-token outline with ids |
| Look again after a press | another image | **11 tokens** (diff of what changed) |
| Press + check the effect | action, then screenshot | 35–65 tokens, diff returned with the press |
| `ps aux` | 101k tokens of terminal | **981 tokens** (salient head/tail, runs collapsed) |
| Last night's logs (demo) | — | 391k raw → 1.3k sent (**99.7%** kept out) |

## Why it's cheap

### 5 · Apps are APIs, not screens
Most Mac apps ship a scripting dictionary. `sdef Notes` reads it straight from the app bundle (no
Xcode) as a compact outline, with the standard suites folded to one line. That's **256 tokens for
all of Notes**: 197 for Reminders, 352 for Calendar. Then one `osa` script does the whole job off
screen: no observation, no element ids, no focus changes, nothing moving under your cursor.

```
sdef Notes note
osa <<E
tell application "Notes" to make new note at folder "Notes" with properties {name:"Groceries", body:"eggs, milk"}
E
done created "Groceries"
```

The GUI path for the same task (open, find "New Note", press, type title, type body, check) is
5–8 actions plus outlines. `jxa`, `shortcuts run NAME` and `clip`/`clip set` ride along.
`do shell script` inside a script is held to the same risky-command policy as `$`.

### 6 · Interactive programs read as screens, not byte streams
`term open py python3`, `term send py "x = 6*7{enter}"`, `term read py`. REPLs, `ssh`, `psql`,
debuggers, `top` and full-screen TUIs run in a real PTY behind a VT100 emulator. The model reads the
**rendered screen**, and later reads are diffs. `top` writes about 2.5k tokens of escape codes every
5 seconds; its screen is ~700 tokens, and an unchanged screen reads back as `(no change)`. Keys use
`{enter} {up} {tab} {esc} {ctrl-c}`. The PTY is the controlling terminal, so ^C really interrupts.
Waits end when the screen goes quiet or `--until PROMPT` appears: no sleep-and-poll loops.

### 7 · A cheap model first, a strong one only when it's needed
`--cascade claude-sonnet-5-5` starts the run on `-m` (say Haiku 5.5, 20× cheaper per input token)
and hands the **same history** to the strong model after two stalled steps (a failed command or an
unparsable reply). Most runs never stall, so they cost cheap-model prices. The hard ones pay
strong-model prices only from the step where they got hard, and the strong model inherits
everything the cheap one already observed. Each step is priced at the model that ran it.

### 8 · Follow-ups ride the cache
After a run, Enter continues the **same session**: same history, same shell, same terminals, same
AX ids. Everything before the new task is a prompt-cache read. In the demo, the follow-up is
**98% cached** and needs 2 calls:

<p align="center">
  <img src="docs/media/followup.png" width="720" alt="A follow-up turn: the first run collapsed above, the follow-up question answered in 2 model calls with 98% of the prompt cached">
</p>

### 9 · Repeat work is free, and so are its variants
A finished run is saved as a trajectory with stable element locators. Literals that the task shares
with its steps become **typed parameters**: `copy ./src/f1.txt into ./out_a` is saved as
`copy {path1} into {path2}`, so `Copy ./src/f3.txt into ./out_b` **replays with zero model calls**.
Bound values must fit their kind's safe pattern (a path can't carry `; rm -rf ~`), and only whole
tokens are replaced (`5` in `head -5` is a parameter, the `5` in `2025` is not). If the UI drifted,
the model takes over from the failed step. Follow-ups never replay or teach trajectories, because
they lean on context.

### 10 · Every run comes with a receipt
Prompt tokens, cached share, output, tokens kept out of context, time to first action and dollars,
per model call. The bar shows them live. The terminal UI, the `infinite runs` ledger and the web
dashboard show them afterwards.

<p align="center">
  <img src="docs/media/panel-done.png" width="720" alt="A finished run: time to first action, total time, 6 model calls, 8.7k prompt tokens, 77% cached, 389k tokens kept out of context">
</p>

## Why it's safe

- **Auto or Confirm.** Hands-off, or approve every command that changes something.
- **Built-in risky-command policy**: `sudo`, `rm -rf /`, force pushes and `curl | sh` always ask,
  including inside AppleScript (`do shell script`), and text typed into a live terminal.
- **Your policy file**, `~/.infinite/policy.toml`:

  ```toml
  [commands]
  deny    = ["git push", "\\bdd\\b"]          # never, no prompt
  confirm = ["brew install", "pip install"]  # always ask, even with --yolo
  allow   = ["rm -rf \\./build"]              # skip the built-in prompt

  [apps]
  deny = ["Messages", "Mail", "1Password"]   # never read or driven: AX, glance, sdef, scripts

  [limits]
  max_cost = 0.50       # USD per run
  max_tokens = 400000   # for unpriced/local models
  max_steps = 30
  ```

- **Hard spend caps**: `--max-cost` / `--max-tokens` (or Settings › Efficiency) stop a run
  *before* the call that would cross them, with status `limit`.

## The Mac app

| | |
|---|---|
| <img src="docs/media/hud.png" width="440" alt="HUD pill showing the step, the command being written and tokens"> | **Live HUD.** Hide the bar and a pill at the top of the screen follows the run: step, the command being written, tokens, stop. |
| <img src="docs/media/overlay.png" width="200" alt="Calculator with its 7 button outlined and labeled press · 7"> | **It shows you, without moving your cursor.** The element being pressed or edited is outlined at its accessibility frame. The HUD and outline are hidden from screen capture, so they never end up in the agent's own observations. |
| <img src="docs/media/confirm.png" width="440" alt="Confirm mode: an Allow this step card for a shell command"> | **Auto or Confirm.** Run hands-off, or approve every command that changes something. Risky commands (`sudo`, `rm -rf /`, force pushes, `curl \| sh`) always ask. Questions from the agent arrive as reply cards. |

- **⌥Space**: tap to open the bar, hold to talk (on-device speech where supported), release to run.
- **Never steals focus**: the bar is a non-activating panel. When a run starts it yields the
  keyboard, so the agent's keystrokes land in your app.
- **Follow-ups**: after a run, keep typing. Earlier turns collapse above the live one with their
  calls, tokens and cache share. ⌘N starts fresh.
- **Escalation you can see**: when the cascade moves to the strong model, a chip shows the model
  and the step where it happened is marked.
- **Tool icons per action**: shell, files, app scripts, terminals, AX, web and screen are told apart at a glance.
- **Any model** from one menu, with a per-provider "escalate to" model and a per-run spend cap in
  Settings › Efficiency. Keys live in the Keychain, and keys exported in your shell profile are
  picked up automatically.
- **No ports**: the app owns the agent process and talks to it over stdio.

## Measured

Measured on an M-series MacBook with macOS 27.2, as the median of 3 runs. Reproduce with
`infinite bench` and [docs/RESEARCH.md](docs/RESEARCH.md).

| | Before | Now |
|---|---|---|
| Agent process → ready | 250 ms | **36 ms** |
| App launch → agent start | +380 ms (login shell first) | **0 ms** (env pushed later) |
| Observation steps before the first action | 1 model round trip | **0** |
| First call | cold TLS + cache write | **warm TLS + cache read** |
| Enter → first command running (demo, scripted model) | — | **~35 ms** |
| Idle overlay cost | one full-screen window per display | **none** |

## vs screen-watching agents

| | Screenshot / video agents | Infinite |
|---|---|---|
| Observe | image per step, ~1.1–1.7k tok | AX / aria outline with ids, then diffs |
| First step | screenshot, then decide | frontmost app sent with the task |
| Act | `click(x, y)` JSON tool call | `ax press #9`, `web click button "Sign up"`, `$ cmd`: one line each, batched |
| Latency | one action per round trip | commands run as the model streams |
| Failed step | model finishes its reply | stream cut at the failure |
| Cold start | first call writes the cache | prewarmed while you type |
| Scriptable apps | clicked through, step by step | `sdef` + one `osa` script, off-screen |
| Interactive CLIs / TUIs | screenshots of a terminal window | PTY screens + diffs |
| Model choice per step | one model | cheap first, strong on stall, same history |
| Follow-up task | new context, or images re-sent | same session, prefix from cache |
| Repeat task | full re-run | replay, 0 tokens (variants too) |
| Spend control | — | per-run cost/token caps, policy file |
| Models | one vendor | any; no native tool calling needed |
| Other agents | — | MCP server: Claude Code, Codex and Cursor get it as one `run` tool |

## Install

```bash
uv venv && uv pip install -e '.[macos,web]'
```

```bash
.venv/bin/playwright install chromium
```

Mac app (Swift 5.10+, the Command Line Tools are enough):

```bash
app/build.sh --install
```

```bash
open ~/Applications/Infinite.app
```

Grant Accessibility to **Infinite.app** when asked. Click the ∞ in the menu bar to open the bar.
Right-click it for the token dashboard, Settings and Quit. The app runs the backend from this
checkout's `.venv`; point it elsewhere with `INFINITE_BIN` at build time or in Settings.

No API key? Run the demo. The model is scripted, but every command really runs:

```bash
infinite demo
```

## Use from the terminal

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
infinite run -m claude-haiku-5-5 --cascade claude-sonnet-5-5 --max-cost 0.25 \
  "In Notes, create a note titled Groceries with eggs and milk"
```

```bash
infinite run -f "why is the build slow?"     # -f: keep the session open for follow-ups
```

The terminal view streams each command with `sent ← raw` token counts, under a status bar showing
context use, cache-hit rate, output, savings and cost. Piped or with `--plain`, it prints plain lines.
`--cache-ttl 1h` keeps Anthropic's cache warm through long approval waits.

Without a model:

```bash
infinite exec 'ax open Calculator
ax find 7
ax press #9'
```

```bash
infinite exec 'sdef Reminders'               # an app's scripting dictionary, compact
```

```bash
infinite exec 'term open py python3 -q
term send py "sum(range(10)){enter}"'
```

```bash
infinite observe ax Finder      # what the model would see, and its token cost vs a screenshot
```

```bash
infinite ui                     # web dashboard: per-call token bars, timelines, trajectories
```

```bash
infinite runs                   # token receipts of past runs
```

```bash
infinite macro ls               # saved trajectories; `macro run NAME k=v` replays with params
```

```bash
infinite prompt                 # the system prompt (~700 tok) and per-toolset doc cost
```

```bash
infinite bench                  # measure compression and observation costs on this machine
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
risky-command policy, which are denied by default over MCP.

## Protocol

The model replies with commands only, one per line, and can send many per turn. No JSON tool-call
scaffolding and no tool schemas in the prompt:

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
| term | `use term` or first call | `open NAME CMD`, `send NAME TEXT\|<<E`, `read [--until T]`, `close`, `ls` (PTY + VT100 screens, diffs) |
| app | `use app` or first call | `sdef APP [FILTER]`, `osa <<E`, `jxa <<E`, `shortcuts list\|run`, `clip`, `clip set` |
| ax | in the app; else `use ax` or first call | `apps open tree find press set focus type key menu` (menu-bar apps too, by name) |
| web | `use web` or first call | `open snap click fill press text eval back` (`INFINITE_CDP` attaches to your Chrome) |
| screen | `use screen` or first call | `ocr` (text + coords), `shot` (downscaled image), `click X Y` |

Toolset docs are loaded lazily: the prompt carries a one-line index and pays for full docs once,
appended so the cached prefix never changes.

## Providers

`-p anthropic|openai|ollama|lmstudio|vllm|openrouter`, `-m MODEL`, or `--base-url URL` for anything
else that speaks Chat Completions. Defaults come from `INFINITE_<PROVIDER>_MODEL`. Anthropic runs
use explicit cache breakpoints. History only grows between compaction sweeps, so OpenAI and local
servers reuse the cached prefix too.

## How it works

Module-by-module levers: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Pricing research,
measurements and the decisions behind them: [docs/RESEARCH.md](docs/RESEARCH.md).

```
src/infinite/
  agent.py      loop: macro replay → stream → execute as lines complete → compact; cascade, caps, follow-ups
  host.py       JSON-lines host for the app: prepare/prewarm, glance, approvals, ask, stop, targets
  dsl.py        line protocol parser (heredocs, ```sh fences, notes, streaming partials)
  compress.py   ANSI/CR stripping, run collapsing, salient head/tail, JSON outlining, quiet env
  diff.py       outline diffs
  history.py    cache-aware compaction (supersede, trim, fold into progress log)
  ledger.py     JSONL token accounting
  macros.py     trajectory cache: stable locators, induced typed {params}, template matching
  policy.py     policy.toml: command deny/allow/confirm, off-limits apps, spend limits
  providers/    anthropic, openai-compatible, fake; streaming, abort, prewarm
  tools/        shell, fs, term (PTY screens), script (sdef/osa/jxa/shortcuts/clip),
                ax_macos (+ glance), web, screen; registry with lazy toolsets
  mcp.py        MCP stdio server
  tui.py        live terminal UI
  ui/           web dashboard (no build step)
  pricing.py    $/MTok table, INFINITE_PRICE override
  demo.py       scripted session against a generated workspace
  bench.py      local token benchmark
tests/          72 tests (pytest)
app/            native macOS app (SwiftPM, AppKit + SwiftUI)
  Sources/Infinite/
    App.swift          menu bar, ⌥Space (tap = bar, hold = voice), lifecycle
    HostProcess.swift  owns `infinite host`; login-shell env streamed in after start
    Model.swift        observable run state built from host events
    PanelView.swift    command bar: input, live timeline, approval/ask/final cards, token meter
    Windows.swift      glass panels, HUD, click-through, capture-excluded target overlay
    Theme.swift        palette, lemniscate glyph, controls
    System.swift       Carbon hotkey, on-device speech, Keychain, permissions
    SettingsView.swift providers, keys, models, cascade, spend cap, mode, folder, permissions
  build.sh             builds and ad-hoc-signs Infinite.app
```

Developer launch flags for recordings and checks: `--show`, `--run demo`, `--pace 0.08`, `--hud`,
`--capturable`, `--overlay-test [x,y,w,h,label] [--hold]`, `--settings`, `--follow "TASK"` (send a
follow-up when the run finishes).
