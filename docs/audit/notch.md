# Infinites on Mac

![Expanded notch with three sample sessions](notch.png)

The preview uses an offscreen SwiftUI render and synthetic tasks. It shows the selected Infinite, a running task, a pending approval and a completed task.

## Behavior

The app creates exactly one additional local host when the user chooses **New Infinite**. Selecting a row reuses its existing session. Each session owns its own browser, handles, conversation, cancellations and approvals. The local display consumes existing events. Switching, timers, minimizing and restoring introduce no model calls. There is no coordinator model. Each additional active model task still draws on the selected account. Each host also has startup and memory overhead.

The top panel sits beneath the display cutout or menu bar. The compact panel never takes keyboard focus. A task normally dismisses the command bar on submission. Select a waiting row to review the action or answer a question. The group picker works locally even with active-window sharing disabled. Its selection controls visibility only. It does not grant the agent access to those apps or feed window titles into its prompt.

App groups use live NSRunningApplication instances. Individual windows use Accessibility element references. The picker excludes hidden apps, already minimized windows and applications assigned to another group. A failed restore stays available for retry. User-restored and closed items are released. A normal quit tries to restore the groups. The list is in memory. Use the Dock to recover from a crash.

Background sessions continue using inference, local file operations, typed app adapters and isolated headless browsing. They wait before starting interactive tools until selected and pulled out. A switch cannot undo an in-flight operation. Apps may activate themselves, throttle or reject commands while hidden. The groups do not isolate the filesystem, accounts or external services. Avoid assigning overlapping edits.

## Measurements

Apple Silicon, macOS 27.2. An earlier [six-task run](live-final.json) and [three additional tasks](live-freeform.json) were repeated on the new [core](notch-live.json) and [additional](notch-freeform.json) paths with the connected ChatGPT plan. Both used gpt-6.3-astra. These are single regression runs using disposable data. They do not establish general accuracy or a stable network latency distribution.

| Metric | Earlier | Notch build |
|---|---:|---:|
| Correct results | 9/9 | 9/9 |
| Screen requests | 0 | 0 |
| Model calls across seven model tasks | 12 | 12 |
| Reported input + output tokens | 6,097 | 5,152 |
| Total elapsed for seven model tasks | 23.24 s | 21.81 s |
| Median latency for those tasks | 3.19 s | 3.82 s |
| Slowest task | 5.12 s | 4.81 s |

Token use fell 15.5%. Total time fell 6.2%, while median latency increased. The separate SwiftUI launch, native task and ChatGPT follow-up finished in 3.55 s with 202 tokens. Plan dollars and quota impact remain unknown. The user interface and prompt measurements are separate. The subscription checks ran before the final AppKit visibility fix, which left the Python runtime and prompts unchanged.

For 150 repeated observations of 50 entries in a 3,000-file directory, median time fell from 1.397 ms to 0.341 ms. A repeat measured 0.363 ms. The rendered list fell from 1,906 to 1,176 characters, or 530 to 327 estimated tokens. The default system prompt fell from 560 to 436 estimated tokens. The implementation still stats current entries, checks source versions before use and preserves per-item verbs in structured results.

## Checks

- Three concurrent bundled hosts each reached a separate approval. The middle request was stopped. Only the other two verified copies appeared. Zero model calls.
- Three disposable AppKit processes were hidden, tracked and restored. Early tests exposed stale visibility state. The corrected app reads NSRunningApplication state on the main run loop and verifies the transition. The real test passed twice.
- The individual-window state machine was tested with a user-restored window, a closed window, an already minimized window and a failed restore. Real cross-app Accessibility minimization still needs a manual check after consent.
- Five Swift tests passed against the packaged backend. Python 3.11 and 3.13 each passed 148 tests. The live AX read skipped and the destructive clipboard test was deselected. The ad hoc signature, CLI, host and unattended controls passed smoke tests.

Run from the repository root after building the preview. The shelf smoke test briefly opens three disposable apps.

~~~sh
.venv/bin/python -m bench.graph
INFINITE_BIN="$PWD/app/build/preview/Infinite.app/Contents/Resources/runtime/infinite" \
  swift test --package-path app -Xswiftc -plugin-path -Xswiftc "$(dirname "$(xcrun --find swift)")/../lib/swift/host/plugins/testing"
tmp=$(mktemp -d)
swiftc app/Sources/Infinite/WindowShelf.swift app/scripts/shelf-smoke.swift -o "$tmp/shelf-smoke"
"$tmp/shelf-smoke"
~~~
