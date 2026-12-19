# Infinite audit · 18 December 2026

> Historical snapshot of c0e86ff. See the [current results and release gates](../superpowers/plans/2026-12-18-infinite.md) for the implementation that followed.

**Make a successful task mean the intended change actually happened.** Infinite can already read a Mac as text, act through a script or shell, and reuse work. The biggest opportunity is deciding when those shortcuts are safe. A replay wrote yesterday’s answer into today’s file and returned success in the offline checks below.

[Implementation plan](../superpowers/plans/2026-12-18-infinite.md) · [Raw results](baseline.json) · [Repeat the probes](../../bench/audit.py) · [Approval](approval.png) · [Settings](settings.png) · [Dashboard](dashboard.png)

## What’s here

Infinite 0.1.0 is a local computer-use runtime with four entry points. The Mac app is its best product surface. A user can summon it over another app, describe a task and keep working while it runs. The CLI and local dashboard launch tasks too. MCP exposes the tools to an external agent that supplies its own reasoning and billing.

| Path | Responsibility | Keep |
|---|---|---|
| SwiftUI/AppKit → JSON lines → Python host | Hotkey, speech, command bar, HUD, target overlay, approvals, history and account connections | Native shell, stdio, visible stop and explicit follow-ups |
| CLI and Rich TUI → Agent | Terminal control, pipes, scripts and demo | Scriptability and offline fixtures |
| Dashboard → CLI subprocess → JSONL → SSE | Run launcher, live history and receipts | Local operation, no frontend build dependency |
| MCP → Registry | Batch tools without the Infinite model loop | Small tool surface, shared policy once fixed |
| Agent → provider → parser → Registry | Stream commands, execute, compress, compact, escalate or replay | Structured observations, lazy tools and cheap deterministic operations |
| Registry → shell, files, PTY, app scripts, AX, browser, OCR and pixels | Real effects with the user’s privileges | Prefer precise interfaces, reserve pixels for gaps |

**Repository scope.** Started from a clean checkout. Local `main`, tracking `origin/main` and the live GitHub head were all `c0e86ff`. One worktree, 24 commits, 76 tracked files including seven PNGs and 12,476 non-PNG lines. No other local or advertised remote branches, tags, pull-request heads or stashes. Checked with `git branch -avv`, `git worktree list`, `git stash list`, `git ls-remote --heads --tags origin` and `git ls-remote origin 'refs/pull/*/head'`. No merge or branch recovery work is indicated. The last two commits introduced accounts and replaced the visual theme after the main documentation update.

The review covered the tracked Python and Swift sources, dashboard, fixtures, tests, packaging, documentation and media. It combined source review with selected execution. No live model request, account authorization, real desktop control or billing reconciliation was attempted. No production behavior changed.

## What failed

The first six rows are reproducible with `bench/audit.py` using temporary state and scripted outputs. Dollar figures use intentionally artificial rates to make boundary errors obvious.

| Check | Observed | Consequence |
|---|---|---|
| Source changed from blue to green between identical requests | Second run saved blue again, `replayed=true`, `status=done` | A successful command can produce a stale artifact. |
| Cap of one token, then a separate cap of $0.01 | Each allowed a call, estimated 596 tokens and finished `done`. Synthetic price $0.596 each, actual model spend $0 | The advertised stop-before-crossing guarantee is false. |
| Follow-up lowers limit from 10,000 to 1 | Agent kept 10,000 | A user can see a different configuration from the one in force. |
| Read one 100,000-character line | 27,779 estimated tokens against a 1,200 budget | One tool can exceed the default 24,000 context target. |
| Compress three status lines, 200 / 503 / 200 | The 503 disappeared even with spare budget | A meaningful failure can look like routine repetition. |
| Open the local form, then request a full snapshot on turn two | First action passed. Second reported `TargetClosedError: Playwright connection closed` | Session reuse fails on a browser workflow. |
| Render a 14-item file write | Visible approval ends at item 7. Allow is enabled | The user cannot inspect everything being approved. [Render](approval.png) |
| Compile on declared Python minimum | Python 3.11.17 rejects the f-string in [macros.py line 114](../../src/infinite/macros.py#L114) | Fresh installs on a supported runtime cannot import the CLI. |

The color test deliberately supplies a scripted correct first answer, changes the input and inspects the file after replay. It tests whether the runtime invalidates a stale recipe. It says nothing about how often a particular model gets the first answer right.

## Where time goes

Apple M4, macOS 27.2, arm64, Python 3.13.16, heuristic tokenizer. Each host trial starts a fresh interpreter, sends the demo with zero artificial pacing, uses a real local workspace and tools, and times emitted events. No app launch, model inference or network round trip is included. Values are medians. Small samples show direction, not reliable tail estimates.

| Path | Trials | Time | Interpretation |
|---|---:|---:|---|
| Spawn → ready | 11 | 44.8 ms | Protocol availability |
| Start immediately after ready → first action / finish | 11 | 160.4 / 343.0 ms | Includes demo fixture creation and startup contention |
| Start after provider probes → first action / finish | 11 | 28.3 / 204.1 ms | Waiting before Start is excluded. Moving the wait would not itself improve launch. |
| Persistent shell drains 1 / 2 / 4 MiB | 5 each | 58.3 / 203.5 / 798.5 ms | 4× the bytes takes 13.7× the time, before compression |
| Miss against 100 / 1,000 saved templates | 7 each | 3.5 / 85.9 ms | Every unrelated task pays for loading and matching old files |
| Parse each growing prefix of 200 lines / parse once | 7 each | 48.8 / 0.46 ms | About 106× difference in parser work. The single parse cannot stream. |

A separate local Chromium experiment ran open → fill → click on [the signup fixture](../../tests/fixtures/form.html) in a warm browser. With the normal network-idle wait it took **567 ms** median. Temporarily replacing only `web._settle` with a no-op in the test process gave **64 ms**. All ten trials checked for the welcome text. Normal samples in ms were 565.41, 566.76, 566.39, 566.95, 568.37. The comparison samples were 63.97, 48.49, 51.60, 67.30, 64.93. This page updates synchronously. On real pages wait for the expected effect and enforce a deadline. [Playwright guidance](https://playwright.dev/docs/api/class-page#page-wait-for-load-state)

**Where 100× is plausible.** A warm, indexed lookup below 0.86 ms would be 100× faster than this 1,000-template miss. A streaming parser that processes each byte once could approach the parse-once reference. Neither implies a 100× faster app. If a model takes two seconds and lookup takes 86 ms, eliminating lookup saves about 4% of the total. The larger product win comes from safely eliminating model turns and unnecessary observations.

## Findings by risk

Paths below are relative to `src/infinite/` or `app/Sources/Infinite/`. These are source findings unless measured above.

### P0 · Correctness and user control

1. **Completion and replay.** [agent.py](../../src/infinite/agent.py#L245) learns after a textual `done` and replays before the normal cancellation/limits loop. There is no workspace fingerprint, input dependency, output check or proof that a read-only question received a fresh answer. The agent records successful commands even on a partially failed plan. The failure counter increments alongside attempts, so `failures > runs` does not quarantine normally recorded failures. [macros.py](../../src/infinite/macros.py#L146) reads the directory twice on misses and substitutes values into command text. Repeated placeholders can produce duplicate named regex groups. AX replay paths containing spaces are emitted without quoting. Disable automatic replay of unverified recipes first.
2. **Spending.** [Limits.hit](../../src/infinite/agent.py#L48) checks cumulative past use. A final call can cross the threshold without another check. Unknown rates silently skip USD enforcement. [pricing.py](../../src/infinite/pricing.py) uses a Claude name table or one global override, including across model changes. [ledger.py](../../src/infinite/ledger.py) can present a partially priced total as complete. Compatible services share the name `openai`. Usage fallbacks omit image costs, and the per-observation savings calculation counts screenshot text without the attached image. [host.py](../../src/infinite/host.py#L255) can issue a paid warm-up on typing, outside the ledger, even if the draft is abandoned or replay wins. The Swift cap field maps malformed input to zero and has no token alternative.
3. **Session integrity.** [Host.start](../../src/infinite/host.py#L301) resumes before constructing the newly requested provider, mode, folder and limits. Logout clears a cache but leaves session objects. [Model.swift](../../app/Sources/Infinite/Model.swift) permits changing the displayed selection between turns. Prepared context can be reused for 120 seconds by PID despite document or selection changes. A new worker thread handles each turn while the browser uses synchronous Playwright objects retained across turns. Give each session one execution owner and an explicit configuration revision.
4. **Policy scope.** [cli.py](../../src/infinite/cli.py#L22) defaults to project-local state, the host to home state, and [mcp.py](../../src/infinite/mcp.py#L67) constructs a context without loading the policy. The CLI evaluates `max_steps` before `_limits` mutates it. AX key, type, menu and open paths lack a consistent pre-action app check. Screen coordinates lack reliable app identity. Script matching and shell regular expressions provide partial coverage. Confirm wraps execution separately, which can prompt twice. Treat arbitrary scripts as privileged operations.
5. **Secrets and retained data.** [auth.py](../../src/infinite/auth.py) stores OAuth credentials and minted keys in a mode-0600 JSON file. Pasted keys use Keychain. The provider factory permits endpoint overrides with connected credentials. Login shell environment imports all `*_API_KEY` values and subprocesses inherit broad environments. Run traces retain task, commands, answer and up to 4,000 characters per result. Saved recipes retain literals. Screenshots and shell scripts use temporary directories without routine cleanup. Isolate credentials from tool execution, pin destinations, minimize retention and redact before persistence.
6. **Stop and partial work.** [providers/base.py](../../src/infinite/providers/base.py#L79) polls abort between incoming lines and sleeps during retries. Idle sockets, blocking tools and replay can delay stopping. Several adapters accept an ended stream without a confirmed terminal event. A truncated trailing command, premature `done` or retried mutation can be consequential. Distinguish emitted text, completed action, verified effect and settled usage. Never retry an uncertain mutation automatically.

### P1 · Throughput, accuracy and recovery

| Area | Source finding | Direction |
|---|---|---|
| Shell, files and search | [shell.py](../../src/infinite/tools/shell.py#L55) copies accumulated bytes and rescans them for a marker. [fs.py](../../src/infinite/tools/fs.py#L20) reads whole files for tiny windows. Search buffers stdout. Edits overwrite in place. | Incremental framing, bounded windows and spill files, range streaming, atomic writes with stale-file checks |
| Context | [compress.py](../../src/infinite/compress.py), [history.py](../../src/infinite/history.py) and [diff.py](../../src/infinite/diff.py) can elide evidence or the full snapshot behind a later diff. Folding may discard follow-up instructions. Repeated estimates rerender history. | Preserve user constraints, counts, failure evidence and one reconstructable base per scope. Add cheap retrieval handles and cached counts. |
| Native apps | [ax_macos.py](../../src/infinite/tools/ax_macos.py#L200) counts emitted rows, still fetches siblings and may scan huge trees for absent matches. Actions use fixed waits. [screen.py](../../src/infinite/tools/screen.py#L65) saves scale but drops crop origin for pixel clicks. | Limit IPC visits and wall time, revalidate the target, use change notifications and test display transforms without clicking a live desktop |
| Web, terminal and scripts | [web.py](../../src/infinite/tools/web.py#L89) selects the first match and waits on network idle. [term.py](../../src/infinite/tools/term.py) polls for silence and can return success after a wait expires. [script.py](../../src/infinite/tools/script.py) has compact dictionaries but successful script execution alone cannot prove the requested state. | Require a unique target, expected page state, fresh prompt or changed object. Keep waits interruptible. |
| Model choice | [prompts.py](../../src/infinite/prompts.py) suggests a modality order. Cascade counts failures and unparsed turns, with no check for repeated successful no-ops. The strong model can persist into the next turn. | Start with explicit routes and task validators. Only change a model within the selected billing source, with a bound and visible reason. |
| Interfaces | [HostProcess.swift](../../app/Sources/Infinite/HostProcess.swift) dispatches each JSON message to the main queue. [PanelView.swift](../../app/Sources/Infinite/PanelView.swift#L160) scrolls on activity. The TUI is reused across turns. Dashboard SSE scans every trace per client every 200 ms and starts at current offsets on reconnect. | Coalesce visual deltas, keep approvals immediate, preserve scroll position, reset per-turn counters and recover missing events from a sequence number |
| Packaging | [build.sh](../../app/build.sh) embeds a checkout-dependent backend path and signs ad hoc. No Swift test target, CI workflow or dependency lock is tracked. | Reproducible builds, runtime compatibility tests, a self-contained signed bundle and fresh-user install checks |

### P1 · Product and UI

[Approval](approval.png) and [Settings](settings.png) are offscreen renders of the current Swift views with synthetic data, isolated preferences and stubbed key availability. [Dashboard](dashboard.png) is the local web UI in Chromium at 1100×700. A synthetic ledger event appeared over SSE and opened without a page error. These are layout checks. They do not establish hotkey behavior, focus transfer, VoiceOver or actual account health.

- Preserve the compact black panel and HUD. A user should see the target, active account, billing source and permission mode before submitting. The existing transcript emphasizes cached and discarded tokens while the actual outcome is lower down. Lead with the requested result and proof. Put token statistics behind a receipt.
- The panel can yield keyboard focus before an approval. Test the advertised shortcuts in that state. The command field is single-line, the panel is fixed at 720 points, and some supporting labels use 16–32% white. Provide multiline input, keyboard navigation, readable labels and reduced motion.
- Settings combines credentials, models, permissions and spend in one scroll. Connection status is inferred from stored records or a listening port. Sign-in errors are routed to a panel that can be hidden. Demo is always ready, so a successful connection may leave Demo selected. The dashboard omits ChatGPT and vLLM, and reopening assumes port 7878 even if the server chose another port.
- Voice authorization is asynchronous. Releasing the hotkey before authorization completes can race microphone start. A partial transcript can submit on timeout. Require explicit confirmation of uncertain speech and show whether recognition is on-device.
- The README’s older icon and screenshots predate the monochrome theme. Fake prefix caching, early abort and discarded tool-output percentages do not establish billed savings. The scripted demo hardcodes the report and a root-cause conclusion. Use it as a tour, never as an accuracy score.

## Subscription connections

**Ship one verified ChatGPT plan path shared by Mac and CLI first.** Do not silently move a user to API charges. The table reflects provider documentation checked for this audit. Service eligibility, account permissions and actual limits require live acceptance.

| Choice | Current implementation | Decision and supporting documentation |
|---|---|---|
| ChatGPT plan | [auth.py](../../src/infinite/auth.py#L198) uses Codex’s client identity and connector scopes. [chatgpt.py](../../src/infinite/providers/chatgpt.py) calls a backend-specific route. Tests mock the issuer and responses. | Use Infinite’s own [local/open-source registration](https://developers.openai.com/siwc/token-sharing-open-source/sign-in), [profile lifecycle](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) and [public Responses API](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference). Check [eligibility](https://developers.openai.com/siwc/token-sharing-open-source) again before paid or hosted distribution. |
| GitHub Copilot | GitHub Models via a gh login. A stored login can be labeled ready without inference. | [GitHub Models was retired on July 30, 2026](https://docs.github.com/en/github-models). Remove the preset and automatic gh probes. Evaluate a distinct [Copilot SDK integration](https://docs.github.com/en/copilot/how-tos/copilot-sdk/setup/github-oauth) with user authorization, entitlement checks and explicit limits on delegated tools. |
| Claude | Direct Anthropic API key or external Claude Code using Infinite MCP | Keep direct API billing separate. [Anthropic’s rules](https://code.claude.com/docs/en/legal-and-compliance) distinguish their own sign-in from third-party credential routing. Keep Claude Code in charge of its login. Never collect Claude plan credentials. |
| OpenRouter | PKCE mints an account key. A pasted or shell key may take precedence. | Label as [OpenRouter credits](https://openrouter.ai/docs/use-cases/oauth-pkce), show the effective key source and offer key limits. |
| Other | OpenAI API, Anthropic API, compatible endpoints, Ollama, LM Studio and vLLM | Separate per-token API billing, custom endpoint, local compute and demo. A model name cannot identify the payer. |

## Verification notes

- Python foreground run with temporary HOME and state, no provider keys, isolated gh config and existing Chromium cache returned **79 passed, 1 skipped, 1 deselected** in 12.04 s. Accessibility was unavailable. The clipboard round-trip was excluded because it replaces the system clipboard and restores text only. An earlier background run alongside the Swift build had one PTY interrupt/exit failure. The cause is unresolved.
- Swift release build completed in 31.19 s with two linker search-path warnings. The offscreen harness also reported a deprecated audio tap API. No install or release signing was performed.
- The first saved run completed both groups of 11. A [second run](repeat.json) with a process watchdog reproduced an exploratory `KeyError: 'AXIsProcessTrusted'` on 1 of 11 immediate starts and 0 of 11 starts after probes. The six outcome defects repeated. Stress simultaneous permission probes and prompt generation before attributing a cause.
- The existing tests exercise many pieces well, including parsing, simulated providers, local redirects, shell, PTY, SDEF, form actions and HTTP guards. They do not measure real-model task completion, cancellation under a silent provider, end-to-end subscription billing or a packaged Mac user journey.

Run from the repo root in a project venv with macOS and web extras, Chromium and pytest, without the optional tokenizer. The audit script uses a new temporary directory and prints JSON. It measures current behavior, so a successful exit does not mean the defects have been fixed.

```sh
.venv/bin/python bench/audit.py
scratch="$(mktemp -d)"
env -i PATH="$PWD/.venv/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  HOME="$scratch" INFINITE_HOME="$scratch/state" GH_CONFIG_DIR="$scratch/gh" \
  PLAYWRIGHT_BROWSERS_PATH="$HOME/Library/Caches/ms-playwright" TMPDIR="$scratch" \
  .venv/bin/python -m pytest -q -rs --deselect tests/test_script.py::test_clipboard_roundtrip --durations=8
swift build --package-path app --scratch-path "$scratch/swift" -c release
"$(uv python find 3.11)" -m compileall -q src
```
