# Infinite on Apple Silicon with a connected ChatGPT plan

December 18, 2026 · macOS 27.2 arm64 · preview runtime `170a4f4` · automatic selection resolved to `gpt-6.3-astra`

**All nine tasks passed on the final build.** Seven used the connected ChatGPT plan. Two ran entirely on device. The model tasks took a median 3.19 s and a maximum 5.12 s. No task requested the screen or a system pointer action. The browser used named controls inside a separate headless Chromium process.

## Final results

| Independently checked outcome | Time | Model calls | Input + output tokens |
|---|---:|---:|---:|
| Count 100,001 lines including a final line without newline | 101 ms | 0 | 0 |
| Copy the log and compare all bytes | 58 ms | 0 | 0 |
| Extract the active blocker from a handoff | 3.19 s | 1 | 167 + 7 |
| Sum only paid orders | 1.89 s | 1 | 182 + 6 |
| Save the current ticket identifier and check file contents | 3.05 s | 2 | 1,160 + 33 |
| Reserve a ticket on a local form, check one POST and the exact receipt | 3.82 s | 2 | 1,405 + 29 |
| Join the release memo to an owner in a separate CSV | 4.45 s | 2 | 1,123 + 17 |
| Select paid orders under a threshold | 1.74 s | 1 | 182 + 5 |
| Create an ordered P1 handoff and check both lines | 5.12 s | 3 | 1,725 + 56 |

[Core cases](live-final.json) and [additional language cases](live-freeform.json) used **12 model calls, 5,944 input tokens and 153 output tokens**. All 6,097 tokens were reported by the provider. No cached reads were reported. Infinite supplied no API key or alternate payer. Subscription dollar cost and plan quota impact are unknown. The zeros in native receipts refer to inference only. The counts here exclude diagnosis, earlier builds, the separate GUI test and model discovery.

The [SwiftUI test](../../bench/mac_app.py) launched the signed preview executable, submitted a native line count through the command bar, followed up on the same session and checked both traces. The second answer correctly identified Maya as the shift owner. Launch to the logged answer took **4.59 s**, including the app's follow-up delay. It used one plan request with 214 input and 6 output tokens. The launcher supplied a temporary trace directory and a restrictive policy to the bundled backend. Active-window sharing, code, pointer access and login shell imports were disabled. This tests submission and completion through the real app. It does not verify visual layout, hotkeys, VoiceOver or voice input.

## What changed and where the numbers can mislead

- On the [earlier preview](live-before.json) at `4ee441f`, the same four model tasks took **171.25 s** in total, with 10 calls and 16,014 tokens. On the final preview they took **11.94 s**, with 6 calls and 2,989 tokens. That is 40% fewer calls and 81% fewer reported tokens in this comparison. Two unusually long generations dominated the first run. Both builds got those four outcomes right. One pair cannot establish a general speedup.
- The earlier host emitted duplicate route events for direct operations. The harness records route events, so repeated native route labels in the baseline do not imply two copies. A separate live stream probe showed the model sending a progress message and a final answer that each contained the same command. Infinite now excludes progress messages from execution.
- During development the first harness rejected legitimate discovery commands. A later GUI check rejected a redundant ranged read. The fixture now allows bounded reads of its named files. Short, complete answer requests no longer expose tools after the read. A browser request also timed out before explicit navigation was moved into the registry ahead of inference.
- [Three runs at ea48a17](live-mac.json) passed 18/18 core cases, with a model median of 3.03 s. The [next language check](live-timeout.json) at `d06fcd3` passed 2/3. One CSV question exceeded 35 s. Its interrupted usage is unknown, even though the receipt has zero recorded tokens. The final build recognizes questions about a single named local document. These examples informed implementation. A blind accuracy estimate requires fresh tasks.
- The local copy took 12 ms on the earlier build and 58 ms on the final run. Timing includes concurrent host startup work. In a [separate local run](live-warm.json), the harness waited one second after host readiness and alternated 12 counts with 12 verified copies, deleting the destination between trials. All 24 passed, with medians of 2.08 ms and 3.59 ms respectively. This does not establish improved startup performance.

## Scope and reproduction

The backend harness measures elapsed time from sending the JSON request to the host's idle event. It excludes process startup and independent checks. The final suite used generated local data, an allowlist policy, a five-step limit, a 35 s stop timer per task and no automatic approval. Median uses the mean of the middle pair for even samples. The small-sample p95 is the nearest-rank observation. The earlier baseline predates the timer. No personal files, third-party submissions or production service accounts were needed beyond the ChatGPT connection.

The packaged CLI and MCP rejected unattended screen control. The default registry disables arbitrary code, general screen capture and pointer use for agents. A permitted pointer path requires a recent same-window search miss and distinct approvals for local OCR and a single click. Tests simulate changed focus, hidden or actionable targets, duplicate labels, timeouts and declined reviews. Accessibility was unavailable on this Mac. No live pointer click was performed. Native Apple Events writes and multi-display behavior remain unverified. Enabling arbitrary code grants privileges outside these controls.

Python 3.11 and 3.13 each passed 145 tests. One live AX test skipped and the destructive clipboard round-trip was deselected. Both Swift tests passed with the Command Line Tools testing plugin path supplied. The ad hoc signature and packaged CLI, host and MCP smoke tests passed. The offline suite passed 60/60, including 18 expected refusals.

With the [development environment](../../README.md) ready, build and run the local checks.

~~~sh
INFINITE_BUILD_DIR=build/preview bash app/build.sh
.venv/bin/python app/scripts/smoke.py app/build/preview/Infinite.app
.venv/bin/python -m bench.warm
~~~

The following commands consume ChatGPT plan allowance and require an existing Infinite connection. The final command opens and closes its own preview app process. Run without an INFINITE_POLICY override so the additional local restrictions apply.

~~~sh
.venv/bin/python bench/live.py --live --out /tmp/infinite-core.json
.venv/bin/python bench/live.py --live --unseen --out /tmp/infinite-language.json
.venv/bin/python bench/mac_app.py --live
~~~
