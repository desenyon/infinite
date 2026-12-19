# Research notes and the decisions they drove (Dec 2026)

## Token economics

From Anthropic's prompt-caching docs (platform.claude.com/docs/en/build-with-claude/prompt-caching):

| Sonnet 5.5, $/MTok | input | cache write 5m | cache write 1h | cache read | output |
|---|---|---|---|---|---|
| | 2.00 | 2.50 | 4.00 | **0.10** (0.05×) | **10.00** |

- An output token costs **100×** a cached input token. Cutting output matters more than anything
  else, so we use the terse line protocol, store commands only, and cut the stream early (below).
- Rewriting a cached prefix costs 1.25× (5m) or 2× (1h), against 0.05× for reading it. Any edit to old
  history (dropping an image, eliding output) re-bills everything after it. **Decision:** history is
  append-only between sweeps, and old images are pruned only in sweeps or past a hard cap of 3, never
  on every screenshot.
- Lookback is 20 blocks per breakpoint. Each step adds about 2–3 blocks, so a breakpoint on the last
  message always finds the previous write.
- The minimum cacheable prompt is 512 tokens on 5.x models. The ~500-token system prompt alone sits
  under it; the system-block breakpoint only pays off once tools load. That costs nothing, so it stays.
- 1h TTL: exposed as `--cache-ttl 1h` for runs that wait on human approval longer than 5 minutes.
- OpenAI Chat Completions: `stream_options.include_usage` adds a final usage chunk with
  `prompt_tokens_details.cached_tokens`. Some gateways drop that field, so usage is estimated when it
  is missing.

## Streaming and pipelined execution

- Both providers now stream over SSE. Each command runs as soon as its line (or heredoc) is complete,
  so tool latency overlaps generation.
- **Early abort:** when a command fails, or `done`/`ask` arrives, the connection is closed. The model
  stops generating commands that would never run, and those output tokens are never billed. Measured
  in `tests/test_agent.py::test_pipelined_execution_and_abort_on_failure`: a reply carrying 40 commands
  after a failure is cut off before most of them are generated.
- Retries happen only before the first event, so a retry never duplicates output.

## Accessibility tree findings (measured on this machine)

| Change | Before | After |
|---|---|---|
| Attributes fetched once per node (were fetched twice) | 2N IPC calls | N |
| Walk stops at the node/char budget (used to keep walking hidden subtrees) | full tree walked | bounded |
| Electron/Chromium: set `AXManualAccessibility` | Discord: 7 lines, no content | 156 lines of real UI, 1.7k tok |
| Depth limit counts visible levels, not raw DOM depth | web content cut at depth 14 | full depth |
| `AXEnhancedUserInterface` only for Chromium browsers | Finder exposed a recursive tree | fixed |
| Unlabeled images and text echoing their parent dropped | noise lines | gone |

`AXEnhancedUserInterface` is global app state that changes how some apps behave (Finder, window
animations), so it is never set on non-browser apps.

## Startup and hot paths

| | Before | After |
|---|---|---|
| `import infinite.cli` | 57 ms | 22 ms (httpx deferred until a provider is built) |
| Compress 1.5 MB of output | 87–97 ms | unchanged; well under a model round trip |
| Persistent shell round trip | 0.1 ms | unchanged |

## UI

- Terminal: rich `Live` with transient rendering. Finished steps go to scrollback, so terminal history
  stays clean. Numbers ease toward their targets, and bars use eighth-blocks for sub-cell motion.
- Dashboard: stdlib HTTP server and a single HTML page with no build step and no external requests.
  Server-sent events stream trace lines as they are written (half-written lines are never sent). The
  server binds to 127.0.0.1, checks the Host header (against DNS rebinding), and requires a per-launch
  token on every API call, because the dashboard can start runs that execute shell commands.
