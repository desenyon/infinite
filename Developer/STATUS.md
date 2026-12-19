# Infinite · Mac verification

## December 19, 2026 · Apple Silicon · macOS 27.2

[Settings](Previews/Settings.png) · [Narrow window](Previews/Settings-compact.png) · [Accounts](Previews/Accounts.png) · [Models](Previews/Models.png) · [Agent](Previews/Agent.png) · [Plan and references](PLAN.md)

### Permissions across updates

Installed **build 105** (`145f53a`) at `~/Applications/Infinite.app`. The prior ad hoc builds changed identity as their contents changed. Builds 104 and 105 had distinct code hashes. Each passed the other's designated requirement, bound to `dev.infinite.app` and one dedicated local certificate. The installer rejected the old ad hoc identity as an incoming update.

After the initial grant on 104, Settings showed Microphone and Accessibility granted and local listening active. Installed 105 without either setup flag. Its startup diagnostic returned `Build=105 Accessibility=true Microphone=true HandsFree=true`. The selected ChatGPT account and the hands-off and parallel voice preferences survived. Eight concurrent launch attempts left one accessory app, with the build path pointing at the same installed copy.

macOS manages access. The app saves the user's hands-free preference and checks the actual grant on launch. It never writes permission records. This test covers one Mac and one local identity. New Automation targets, a different signer or revoked access can still need consent.

### Three physical displays

The installed app placed its tab flush with each physical top edge, opened the session drawer and listed one disposable window per display. WindowServer confirmed the actual frames. On the built-in camera display the tab was 378 × 33 points. Both external displays used 164 × 30 points. Picker loads took 77, 30 and 29 ms on the wide, built-in and portrait screens respectively.

The previous implementation could warn during a successful minimize under CPU load. After dispatching each change once and checking all three animations together, build 105 minimized three windows to Stage Manager thumbnails in 585 ms. Pull out restored the same processes, window IDs and frames in 2.57 s. The helper separately hid and restored all three test apps in 58 ms and 148 ms. These checks used disposable windows and no pointer injection.

### Warm host on build 105

Thirty five-turn conversations in a generated folder of 3,000 files passed all 150 checks. No model calls, review prompts or screen operations occurred. Timing includes JSON transport and excludes speech. Startup reached ready at 274 ms and provider discovery completed at 701 ms from launch.

| Local request | Median | 95th percentile |
|---|---:|---:|
| List the first page | 0.596 ms | 1.132 ms |
| Count the visible files | 0.306 ms | 0.467 ms |
| List the next page | 0.469 ms | 0.652 ms |
| Total the visible sizes | 0.290 ms | 0.618 ms |
| Find an exact filename | 0.264 ms | 0.502 ms |

### Release checks

- 71 Swift tests passed in 57.63 s with the installed host, generated speech and offscreen rendering. The tests exercised all four Settings pages at widths of 416, 748 and 870 points. A live menu check confirmed that the send choices appeared directly. Mic check returned to listening without submitting a task.
- The Astra drawing benchmark took 0.403 ms median and 0.480 ms at the 95th percentile over 300 frames. These are CPU drawing times without the compositor or display refresh.
- Python 3.11 and 3.13 each passed 322 tests. Each skipped a live Accessibility test because the Python test process lacks that grant. The clipboard test was deselected to preserve pasteboard contents. All 60 offline evaluation cases met their expected outcomes.
- Both staged app bundles passed signature, native CLI, MCP, host and unattended-control checks. The signed Swift app exercised Accessibility separately on the physical displays.
- Quick dictation kept both clauses of the synthetic request with a 1.9 s thinking pause. Long-form speech kept both clauses but transcribed “and” as “Anne”. This remains a useful negative example.

### What happened in the room

The initial “show me my sessions” went to ChatGPT for a question that should have opened a local control. The waiting session then blocked a second spoken request. The app now recognizes this phrasing locally and supports independent starts. On the subsequent live run, the session drawer appeared about 1.32 s after the last detected sound. Measured sound levels approximate the end of speech.

The Chrome self-profile request reached the navigation prompt 1.39 s after the last sound. It verified the redirect in a new signed-in Chrome tab with no model call. Completion took 17.91 s from host start including the manual approval and browser. This trial preceded the opt-in hands-off setting. The final hands-off Chrome path still depends on macOS Automation permission and a signed-in profile.

The news request previously took 29.03 s in a background browser, with three reviews, six calls and 9,357 input plus 162 output tokens. Replaying the submitted words through the installed host after the route change took 195 ms to hand off a visible Google News search, without a prompt, model call or cursor. The two outcomes differ. The earlier route read an article and the new route opens search results. The handoff measurement excludes speech and page loading.

### Connected plan and local routes

Tests used only generated data, disposable directories and a loopback browser form. The benchmark builds and the final installation shared the same Python source. The later UI changes affected settings and window handling. All nine tasks passed their expected outcomes without screen attempts. The plan supplied token counts and no dollar price.

| Cases | Build | Passed | Median | Slowest | Calls | Input / output |
|---|---:|---:|---:|---:|---:|---:|
| Local line count and copy | 99 | 2/2 | 114 ms | 218 ms | 0 | 0 / 0 |
| ChatGPT extraction, calculation, report and form | 99 | 4/4 | 3.46 s | 5.07 s | 6 | 2,499 / 74 |
| ChatGPT cross-file lookup, filtering and report | 101 | 3/3 | 4.38 s | 6.43 s | 6 | 2,573 / 78 |

The 3,000-file microbenchmark took 1.865 ms at the median to scan for a unique fragment and 0.032 ms to look up the same full filename directly. These timings exclude JSON transport and speech. Both return an estimated 12 tokens of tool text compared with 327 for a first page. Local routes make no model calls regardless of the estimated output size.

## Earlier reference results from build 14ef5bf

December 18, 2026 · Apple Silicon · macOS 27.2 · development build

[100 upgrades](100-UPGRADES.md) · [External display](Previews/Notch.png) · [Camera clearance](Previews/Camera.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [Working](Previews/Companion.png) · [2.4-second animation](Previews/Astra.mp4)

### Installed app on December 18

The signed bundle passed CLI, MCP, host and unattended control checks. One accessory instance owns the notch and microphone at `~/Applications/Infinite.app`. The build-directory symlink resolves to the same bundle. Eight simultaneous launch attempts left the owner unchanged. The saved provider is ChatGPT. On reopening after the initial permission prompts, the installed app reported Accessibility, Microphone and hands-free listening enabled. A second burst of eight launches also left the owner unchanged.

The 164 × 30 point control was observed at the physical top of the portrait display. Its global top coordinate changed from −258 to −288 points, eliminating the 30-point gap. Handoff tests moved an offscreen AppKit panel through the Mac’s three display geometries. They checked the actual panel frame, safe camera clearance, pinning, dwell, hiding and the expanded drawer. No pointer events were injected.

Try “Hey Infinite, show my sessions” to open the shelf. Use **+** for a second Infinite. Use the minimize icon beside a session to choose apps or windows, then **Pull out** to restore them. Try “Hey Infinite, list files” and pause to test automatic submission. For extended pauses choose **Until I send** in Settings.

### Measured results on December 18

- All 49 Swift tests passed in debug and release. The release suite used the installed backend and took 49.86 seconds. Both Python 3.11 and 3.13 passed 271 tests each. One live Accessibility test was skipped because the test process lacks that permission. A clipboard round trip was excluded to preserve clipboard contents.
- Three real hosts reached approval concurrently. Stopping one prevented its copy and allowed both other tasks to finish. No models were called. A separate smoke test hid and restored three disposable Mac applications. The first run exposed a false return value from AppKit on successful hides. After the fix, Infinite retained all three handles during parking and cleared them after restoration. Individual AX windows were tested through simulated state.
- Layout tests covered 144 placements, 48 transcript layouts and 24 menu bar configurations. Previews are native renders with simulated data. In release mode, drawing the ribbon took a median of 0.40 ms and p95 of 0.55 ms over 300 offscreen frames after ten warmups, excluding compositor and display refresh. The previous line-based version took 0.86 ms at the median.
- The first 50 entries in a 3,000-file directory took a median of 0.208 ms to list and an estimated 327 tokens. A targeted single result took 1.80 ms and 12 tokens. The search checks more entries, then sends less output. The core tool instructions measured 415 estimated tokens.
- Synthesized speech went through the audio converter, recognizer, wake gate and automatic submission into a real native host. “List files” returned a handle for a test file. The follow-up “How many lines are in object number one?” counted two lines. The host rejected the same handle after an external edit. A separate graph test verified refresh and reuse. These requests made zero model calls.

### Live subscription checks on December 18

The installed runtime used disposable files and a loopback web form. The three additional free-form tasks used the source checkout with the same backend changes. All nine passed without screen attempts. The benchmark counts model calls, which can exceed the number of tasks.

| Route | Outcomes | Median | Slowest | Model calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|
| Native line count and copy | 2/2 | 76 ms | 112 ms | 0 | 0 / 0 |
| ChatGPT extraction, total, report and browser form | 4/4 | 3.54 s | 4.92 s | 6 | 2,498 / 75 |
| ChatGPT lookup across files, order filtering and report creation | 3/3 | 4.13 s | 5.79 s | 6 | 2,561 / 76 |

On an already running host, 12 line counts and 12 verified copies of an 800,004-byte file passed with no model calls. Median latency was 1.84 ms for counting and 3.11 ms for copying. The prior run measured 1.16 ms and 2.02 ms. The graph now checks additional metadata, recognizes several newline conventions and verifies staged destinations. The timings include scheduling and host communication. Further profiling is needed to attribute the difference.

A separate installed-app test launched the UI, counted lines locally and answered a follow-up correctly in 4.25 s combined. That call used 195 input and 6 output tokens. The 13 subscription calls across the three checks used 5,254 input and 157 output tokens. No dollar price was reported. These small fixtures do not measure general accuracy or typical latency.

### Clocked local speech on December 18

Quick dictation received a small on-device vocabulary for app controls and developer terms. In a 20-phrase tuning set spoken by Samantha, Daniel and Karen, case-folded word edits fell from 7, 8 and 6 to 6, 2 and 5 respectively. Across 498 words that is 4.2% to 2.6% word error rate. All 60 wake phrases were detected. “Pool request” for “pull request” remains a recurring error. These clips informed vocabulary selection and are not an independent evaluation of natural speech.

Times start at the beginning of the synthetic file, including its leading silence. Capture stop includes the spoken request. The two automatic rows below use the same recording and a 1.9-second pause between clauses.

| Replay | Wake | Capture stopped | Result |
|---|---:|---:|---|
| Continuous command | 2.06 s | 4.09 s | Sessions once |
| Pause after wake | 2.05 s | 4.95 s | Sessions once |
| Other speech before wake | 4.93 s | 6.92 s | Sessions once |
| Automatic, Quick dictation | 1.55 s | 8.65 s | Both clauses in one request, words correct |
| Automatic, Long-form speech | 2.05 s | 8.67 s | Both clauses together, “and” became “Anne” |
| Manual, 8.2-second pause | 2.05 s | 14.53 s | Both clauses together after explicit finish |

Quick dictation is the default. That build used a quiet interval of 1.65 to 4.5 seconds depending on phrase length, stability and unfinished words. Resuming speech extends the wait. Exact local controls can run immediately. A sufficiently long pause can still split a thought. Only finalized input is eligible for execution.

## Reproduce

Use the macOS 26+ SDK, installed English speech assets, Samantha, Daniel and Karen system voices and the [project environment](../README.md). These checks use generated audio. The three commands containing `--live` spend subscription quota.

```sh
app="$HOME/Applications/Infinite.app"
frames=$(mktemp -d)
.venv/bin/python app/scripts/smoke.py "$app"
.venv/bin/python bench/graph.py
.venv/bin/python -m bench.graph_host
.venv/bin/python -m bench.warm
.venv/bin/python app/scripts/check-instance.py  # needs the installed app running
for speaker in Samantha Daniel Karen; do
    swift app/scripts/compare-speech.swift "$speaker"
    swift app/scripts/compare-speech.swift "$speaker" --hint
done
INFINITE_BUILD_NUMBER=$(plutil -extract CFBundleVersion raw "$app/Contents/Info.plist") \
  INFINITE_BIN="$app/Contents/Resources/runtime/infinite" INFINITE_RENDER_SETTINGS="$frames" \
  INFINITE_RENDER_NOTCH="$frames/roster.png" INFINITE_FRAMES=1 INFINITE_FRAME_BENCH=1 \
  app/scripts/check-voice.sh -c release
ffmpeg -framerate 30 -i "$frames/astra-%d.png" -c:v libx264 -crf 15 -pix_fmt yuv420p "$frames/Astra.mp4"
swiftc -parse-as-library app/Sources/Infinite/WindowShelf.swift app/scripts/shelf-smoke.swift -o "$frames/shelf"
"$frames/shelf"
.venv/bin/python bench/live.py --live --cli "$app/Contents/Resources/runtime/infinite" --out "$frames/live.json"
.venv/bin/python bench/live.py --live --unseen --cli "$PWD/.venv/bin/infinite" --out "$frames/extra.json"
# Quit Infinite before the isolated launch check.
.venv/bin/python bench/mac_app.py --live --app "$app"
```

### README motion

The mark uses the same Swift drawing code as the app. Rebuild the still and 2.4-second loop with the optional `img2webp` encoder from libwebp. The app has no dependency on this encoder.

```sh
work=$(mktemp -d)
swiftc -O -parse-as-library app/Sources/Infinite/Astra.swift app/scripts/render-mark.swift -o "$work/render-mark"
"$work/render-mark" "$work/mark"
img2webp -loop 0 -lossy -q 92 -d 40 "$work"/mark/*.png -o Developer/Previews/Astra.webp
cp "$work/mark/astra-00.png" Developer/Previews/Astra.png
```

### Physical display check

Start from an idle app with Accessibility enabled. Quit it normally first. This creates one disposable window on each current display. The app checks process ownership, exact window identities, frames, picker labels and restoration with macOS Accessibility and WindowServer. Interacting with the picker or changing displays during the run can interrupt it.

```sh
swiftc -parse-as-library app/Sources/Infinite/WindowShelf.swift app/scripts/shelf-smoke.swift -o "$frames/InfiniteDisplayFixture"
token=$(uuidgen)
"$frames/InfiniteDisplayFixture" --serve "$token" &
fixture=$!
open -g --stdout "$frames/displays.log" "$app" --args --permission-status --check-displays "$token"
wait "$fixture"
cat "$frames/displays.log"
```

## Remaining checks

A few live commands establish individual outcomes. They cannot establish a room-wide error rate or general speed advantage. False activations over time, Bluetooth input changes, energy and physical dragging between displays still need measurement. Listening is local and uses energy. Anyone within microphone range can trigger a command. Spoken tasks disable pointer and code execution and require confirmation for changes.
