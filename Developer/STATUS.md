# Infinite · Installed build 14ef5bf

December 18, 2026 · Apple Silicon · macOS 27.2 · development build

[100 upgrades](100-UPGRADES.md) · [External display](Previews/Notch.png) · [Camera clearance](Previews/Camera.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [Working](Previews/Companion.png) · [2.4-second animation](Previews/Astra.mp4)

## Installed app

The signed bundle passed CLI, MCP, host and unattended control checks. One accessory instance owns the notch and microphone at `~/Applications/Infinite.app`. The build-directory symlink resolves to the same bundle. Eight simultaneous launch attempts left the owner unchanged. The saved provider is ChatGPT. On reopening after the initial permission prompts, the installed app reported Accessibility, Microphone and hands-free listening enabled. A second burst of eight launches also left the owner unchanged.

The 164 × 30 point control was observed at the physical top of the portrait display. Its global top coordinate changed from −258 to −288 points, eliminating the 30-point gap. Handoff tests moved an offscreen AppKit panel through the Mac’s three display geometries. They checked the actual panel frame, safe camera clearance, pinning, dwell, hiding and the expanded drawer. No pointer events were injected.

Try “Hey Infinite, show my sessions” to open the shelf. Use **+** for a second Infinite. Use the minimize icon beside a session to choose apps or windows, then **Pull out** to restore them. Try “Hey Infinite, list files” and pause to test automatic submission. For extended pauses choose **Until I send** in Settings.

## Measured results

- All 49 Swift tests passed in debug and release. The release suite used the installed backend and took 49.86 seconds. Both Python 3.11 and 3.13 passed 271 tests each. One live Accessibility test was skipped because the test process lacks that permission. A clipboard round trip was excluded to preserve clipboard contents.
- Three real hosts reached approval concurrently. Stopping one prevented its copy and allowed both other tasks to finish. No models were called. A separate smoke test hid and restored three disposable Mac applications. The first run exposed a false return value from AppKit on successful hides. After the fix, Infinite retained all three handles during parking and cleared them after restoration. Individual AX windows were tested through simulated state.
- Layout tests covered 144 placements, 48 transcript layouts and 24 menu bar configurations. Previews are native renders with simulated data. In release mode, drawing the ribbon took a median of 0.40 ms and p95 of 0.55 ms over 300 offscreen frames after ten warmups, excluding compositor and display refresh. The previous line-based version took 0.86 ms at the median.
- The first 50 entries in a 3,000-file directory took a median of 0.208 ms to list and an estimated 327 tokens. A targeted single result took 1.80 ms and 12 tokens. The search checks more entries, then sends less output. The core tool instructions measured 415 estimated tokens.
- Synthesized speech went through the audio converter, recognizer, wake gate and automatic submission into a real native host. “List files” returned a handle for a test file. The follow-up “How many lines are in object number one?” counted two lines. The host rejected the same handle after an external edit. A separate graph test verified refresh and reuse. These requests made zero model calls.

## Live subscription checks

The installed runtime used disposable files and a loopback web form. The three additional free-form tasks used the source checkout with the same backend changes. All nine passed without screen attempts. The benchmark counts model calls, which can exceed the number of tasks.

| Route | Outcomes | Median | Slowest | Model calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|
| Native line count and copy | 2/2 | 76 ms | 112 ms | 0 | 0 / 0 |
| ChatGPT extraction, total, report and browser form | 4/4 | 3.54 s | 4.92 s | 6 | 2,498 / 75 |
| ChatGPT lookup across files, order filtering and report creation | 3/3 | 4.13 s | 5.79 s | 6 | 2,561 / 76 |

On an already running host, 12 line counts and 12 verified copies of an 800,004-byte file passed with no model calls. Median latency was 1.84 ms for counting and 3.11 ms for copying. The prior run measured 1.16 ms and 2.02 ms. The graph now checks additional metadata, recognizes several newline conventions and verifies staged destinations. The timings include scheduling and host communication. Further profiling is needed to attribute the difference.

A separate installed-app test launched the UI, counted lines locally and answered a follow-up correctly in 4.25 s combined. That call used 195 input and 6 output tokens. The 13 subscription calls across the three checks used 5,254 input and 157 output tokens. No dollar price was reported. These small fixtures do not measure general accuracy or typical latency.

## Clocked local speech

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

Quick dictation is the default. Automatic uses a quiet interval of 1.65 to 4.5 seconds depending on phrase length, stability and unfinished words. Resuming speech extends the wait. Exact local controls can run immediately. A sufficiently long pause can still split a thought. Only finalized input is eligible for execution.

## Reproduce

Use the macOS 26+ SDK, installed English speech assets, Samantha, Daniel and Karen system voices and the [project environment](../README.md). These checks use generated audio. The three commands containing `--live` spend subscription quota.

```sh
app="$HOME/Applications/Infinite.app"
frames=$(mktemp -d)
.venv/bin/python app/scripts/smoke.py "$app"
.venv/bin/python bench/graph.py
.venv/bin/python -m bench.warm
.venv/bin/python app/scripts/check-instance.py  # needs the installed app running
for speaker in Samantha Daniel Karen; do
    swift app/scripts/compare-speech.swift "$speaker"
    swift app/scripts/compare-speech.swift "$speaker" --hint
done
INFINITE_BIN="$app/Contents/Resources/runtime/infinite" \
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

## Remaining checks

Real-room speech, false activations over time, Bluetooth changes, energy use, live individual AX windows and physical dragging between displays remain unverified. Listening is local and uses energy. Anyone within microphone range can trigger a command. Spoken tasks disable pointer and code execution and require confirmation for changes.
