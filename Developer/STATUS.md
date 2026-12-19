# Automatic speech, window shelf and graph verification · 7b54aa8

December 18, 2026 · Apple Silicon · macOS 27.2 · development build

[Notch](Previews/Notch.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [Working](Previews/Companion.png) · [2.4-second animation](Previews/Astra.mp4)

## Installed app

The signed bundle passed the CLI, MCP, host and unattended control smoke checks. The installed app at `~/Applications/Infinite.app` uses ChatGPT. The development path is a symlink to that same bundle. Eight concurrent direct launches exited without replacing the owner. The original PID remained active with one 176 × 32 point idle shelf. There was no Dock tile or composer. After reauthorization the app reported Accessibility, Microphone and hands-free enabled. The eight-process duplicate test passed again after relaunch.

The live shelf moved from the portrait display to the ultrawide, centered on each. The automated handoff test supplied the three actual screens, including the built-in Retina display, to the placement controller. It verified the two-sample dwell and the interaction lock. No mouse movement was injected.

Try “Hey Infinite, show my sessions” to open the shelf. Use **+** for a second Infinite. Use the minimize icon beside a session to choose apps or windows, then **Pull out** to restore them. Try “Hey Infinite, list files” and pause to test automatic submission. For extended pauses choose **Until I send** in Settings.

## Measured results

- All 23 Swift release tests passed in 49.92 seconds with synthetic speech, rendering and installed host integration. Python 3.11 and 3.13 each passed 153 tests. The test process lacked Accessibility for one live test. The system clipboard round trip was deliberately excluded to preserve the current clipboard.
- Three separate real hosts reached approval concurrently. Stopping the middle one prevented its file copy. Both others finished correctly with zero model calls. A prior smoke test hid and restored three disposable AppKit apps together. Individual window restoration was covered by simulated tests.
- Layout tests exercised 144 placement cases and 48 combinations of title length, controls and display width. A release render of the ribbon into an offscreen 160 × 92 bitmap took 0.41 ms median and 0.76 ms p95 over 300 draws after ten warmups. This measures drawing time only. The linked previews use SwiftUI with synthetic state and audio levels.
- Four alternating trials of 150 warm queries each compared the file graph to commit `88d5835`. The median of trial medians fell from 0.225 to 0.178 ms for the first 50 entries of a 3,000-file folder. These figures measure only that operation. The listing stayed at 1,176 characters and an estimated 327 tokens.
- Synthesized speech went through the audio converter, recognizer, wake gate and automatic submission into a real native host. “List files” returned a handle for a test file. The follow-up “How many lines are in object number one?” counted two lines. The host rejected the same handle after an external edit. A separate graph test verified refresh and reuse. These requests made zero model calls.

## Live subscription checks

Disposable files and a loopback web form kept the task data synthetic. The six-task run used the installed runtime during release test compilation. All six passed and none attempted screen control. Median ChatGPT latency increased from 3.26 seconds last run. The sample is too small to separate server, host load and implementation effects.

| Route | Outcomes | Median | Slowest | Model calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|
| Native line count and copy | 2/2 | 169 ms | 252 ms | 0 | 0 / 0 |
| ChatGPT extraction, total, report and browser form | 4/4 | 4.34 s | 6.64 s | 6 | 2,474 / 75 |

On an already running host, 12 line counts and 12 verified copies of an 800,004-byte file passed with no model calls. Median latency was 1.16 ms for counting and 2.02 ms for copying.

A separate installed-app test launched the UI, counted lines locally and answered a follow-up correctly in 4.20 s combined. ChatGPT reported one call, 195 input tokens and 6 output tokens. The subscription did not report a dollar cost. Small controlled tasks cannot establish broad accuracy or typical latency.

## Clocked local speech

Quick dictation received a small on-device vocabulary for app controls and developer terms. In a 20-phrase tuning set spoken by Samantha, Daniel and Karen, case-folded word edits fell from 7, 8 and 6 to 6, 2 and 5 respectively. Across 498 words that is 4.2% to 2.6% word error rate. All 60 wake phrases were detected. “Pool request” for “pull request” remains a recurring error. These clips informed vocabulary selection and are not an independent evaluation of natural speech.

Times start at the beginning of the synthetic file, including its leading silence. Capture stop includes the spoken request. The two automatic rows below use the same recording and a 1.9-second pause between clauses.

| Replay | Wake | Capture stopped | Result |
|---|---:|---:|---|
| Continuous command | 2.12 s | 4.09 s | Sessions once |
| Pause after wake | 2.05 s | 4.95 s | Sessions once |
| Other speech before wake | 4.93 s | 6.92 s | Sessions once |
| Automatic, Quick dictation | 1.54 s | 8.65 s | Both clauses in one request, words correct |
| Automatic, Long-form speech | 2.05 s | 8.63 s | Both clauses together, “and” became “Anne” |
| Manual, 8.2-second pause | 2.05 s | 14.53 s | Both clauses together after explicit finish |

Quick dictation is the default. Automatic uses a quiet interval of 1.65 to 4.5 seconds depending on phrase length, stability and unfinished words. Resuming speech extends the wait. Exact local controls can run immediately. A sufficiently long pause can still split a thought. Only finalized input is eligible for execution.

## Reproduce

Use the macOS 26+ SDK, installed English speech assets, Samantha, Daniel and Karen system voices and the [project environment](../README.md). These checks use generated audio. The last two commands spend subscription quota.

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
# Quit Infinite before the isolated launch check.
.venv/bin/python bench/mac_app.py --live --app "$app"
```

## Remaining checks

Real-room speech, false activations over time, Bluetooth changes, energy use, live individual AX windows and physical dragging between displays remain unverified. Listening is local and uses energy. Anyone within microphone range can trigger a command. Spoken tasks disable pointer and code execution and require confirmation for changes.
