# Infinite — architecture

Goal: complete computer tasks with the fewest model tokens, on any model (Claude, OpenAI, open
weights via any OpenAI-compatible server), across GUI *and* CLI.

## Where computer-use agents spend tokens

A screenshot-loop agent (Operator/CUA, Claude computer-use, Skydive's predecessor) repeats:

```
context = system + tool schemas + task + every prior (screenshot, action) pair
model   -> one action (click x,y)
```

Per step cost ≈ `system + schemas + Σ history + new screenshot`. A 1440×900 screenshot is ~1,700
input tokens (Claude: w·h/750 after downscale; OpenAI: 85 + 170·tiles). Ten steps re-send the whole
history ten times: cost grows **quadratically** in step count. One action per round trip multiplies
it again. Pixels are the most expensive encoding of a UI that the OS already exposes as text.

## Levers (each is a module)

| Lever | Module | Mechanism |
|---|---|---|
| Cheapest modality first | `tools/*`, `prompts.py` | Router order: shell/app scripting → file tools → accessibility tree → web aria snapshot → OCR text → pixels |
| Structured observations | `tools/ax_macos.py`, `tools/web.py` | AX tree / aria snapshot serialized as a compact indexed outline (`#12 button "Save"`), layout-only groups flattened, menus collapsed |
| Observation diffs | `diff.py` | Stable element ids → re-observations ship only `+/-` lines; actions auto-return the diff of their effect |
| Output compression | `compress.py` | ANSI/progress-bar stripping, run-collapsing, salient-line-preserving head/tail, JSON outlining, per-result token caps, noise-suppressing env (`NO_COLOR`, `CI`, `PAGER=cat`…) |
| Terse action protocol | `dsl.py` | One command per line instead of JSON tool calls; many per turn (batching = fewer round trips = fewer history re-sends); works on models without native tool calling |
| Lazy toolsets | `tools/__init__.py` | Prompt carries only core command docs + a one-line index; `use ax` loads a toolset's docs on demand |
| Cache-aware compaction | `history.py` | Append-only between sweeps so provider prefix caches hit; when over budget, one sweep elides superseded observations, old images, and old outputs, then collapses the oldest turns into a zero-LLM progress log |
| Store actions, not prose | `agent.py` | Assistant turns are stored as their parsed commands only |
| Streamed, pipelined execution | `agent.py`, `providers/*` | Commands run as their lines complete; the stream is closed on failure or `done`, so unneeded output is never generated |
| Cache-aware pruning | `history.py` | Old images and outputs are removed only in sweeps (rewriting a cached prefix costs 1.25–2×, reading it 0.05–0.1×) |
| Web content in native apps | `tools/ax_macos.py` | `AXManualAccessibility` makes Electron/Chromium apps expose their DOM to the AX outline |
| Trajectory cache | `macros.py` | Successful runs are saved as replayable scripts with stable locators (`ax press @Finder>window"Docs">button"Save"`); repeat tasks run with **zero** model tokens, falling back to the model only at the failing step |
| Accounting | `ledger.py` | Per-step input/output/cache-read/cache-write tokens, raw-vs-sent observation tokens (measured savings), JSONL traces |
| Reach every agent | `mcp.py` | MCP stdio server exposing a single `run` tool (one schema, not dozens) so Claude Code, Codex, Cursor, etc. get the same compressed tools |

## Data flow

```
task ─► macros.lookup ──hit──► replay (0 tokens) ──fail@k──┐
          │miss                                            ▼
          ▼                                     history.seed(done steps, error)
  history.render() ─► provider.complete() ─► dsl.parse() ─► registry.execute(batch)
          ▲                                                    │
          └──── history.add(results) ◄─ compress/diff ◄────────┘
                    │
                    └─ over budget? sweep (elide/summarize) ─► ledger
```

## Native app

```
Infinite.app (Swift) ──stdin JSON──► infinite host (Python) ──► Agent ──► tools
   panel · HUD · overlay ◄─stdout JSON── events: step, delta, action, result, step_end,
                                         approval, ask, target{x,y,w,h}, finish, idle
```

The app owns the agent process, so there is no socket and no auth surface. Tools report what they
touch through `Context.signal` (an AX element's frame, a screen click point). The signal is a UI side
channel and never enters the model's context. The overlay draws it in click-through windows with
`sharingType = .none`, so the agent's own screenshots and OCR never see the overlay or the HUD. The
panel is a non-activating `NSPanel`. When a run starts it gives up key status, so the agent's
keystrokes land in the target app while the panel stays up as a monitor. Confirm mode wraps
`Registry.execute`: any non-observing command waits for an `approve` message. Risky commands go
through the same round trip in either mode. `stop` sets `Agent.cancel`, which aborts the live stream
and stops before the next command. EOF on stdin (the app quit) does the same.

## Provider layer

`providers/anthropic.py` (Messages API, `cache_control` on system + rolling last-user breakpoint),
`providers/openai.py` (Chat Completions; OpenAI, Ollama, vLLM, LM Studio, OpenRouter, Together…;
automatic prefix caching is exploited by the append-only history). All return
`Completion(text, Usage(input, output, cache_read, cache_write))`.

## Roadmap

1. **v0 (this commit)**: everything above, macOS AX + Playwright web + Vision OCR + pixel fallback.
2. Native app: per-app permission scopes, a run history browser in the panel, a signed and notarized build with an embedded Python.
3. Persistent PTY sessions for interactive CLIs (REPLs, ssh, TUI apps rendered as text grids with diffs).
4. App adapters: per-app scripting dictionaries (AppleScript/JXA/Shortcuts) surfaced as commands, so
   "Mail: send", "Calendar: add" never touch the GUI.
5. Learned routing: per-(app, intent) stats from the ledger choose modality automatically.
6. Parameterized macro induction (generalize literals across runs) and semantic macro lookup.
7. Small-model delegation: a cheap local model handles observation→locator grounding; the
   frontier model only plans.
8. Linux (AT-SPI) and Windows (UIA) accessibility backends behind the same outline format.
9. Sandboxed execution (macOS `sandbox-exec` profiles, containers) and policy files.
