# Automatic speech, window shelf and graph verification

December 18, 2026 · Apple Silicon · macOS 27.2 · development build

[Notch](Previews/Notch.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [Working](Previews/Companion.png) · [2.4-second animation](Previews/Astra.mp4)

## Installed app

The signed bundle passed the CLI, MCP, host and unattended control smoke checks. The app at `~/Applications/Infinite.app` reported Accessibility, Microphone and hands-free listening enabled on the final launch. Its saved provider was ChatGPT. One accessory instance ran with a 148 × 25 point shelf and a separate 82 × 46 point floating mark. No Dock tile or composer appeared. A newly signed build can require fresh permission.

Try “Hey Infinite, show my sessions” to open the shelf. Use **+** for a second Infinite. Use the minimize icon beside a session to choose apps or windows, then **Pull out** to restore them. Try “Hey Infinite, list files” and pause to test automatic submission. For extended pauses choose **Until I send** in Settings.

## Measured results

- All 19 Swift tests passed in debug and release with audio and host integration enabled. The release suite took 49.91 seconds and used the installed runtime. Python 3.11 and 3.13 each passed 149 tests. The test process lacked Accessibility for one live test. The system clipboard round trip was deliberately excluded to preserve the current clipboard.
- Three separate real hosts reached approval concurrently. Stopping the middle one prevented its file copy. Both others finished correctly with zero model calls. A separate smoke test hid and restored three disposable AppKit apps together. Individual window restoration was covered by simulated tests.
- Layout tests exercised 144 placement cases and 48 combinations of title length, controls and display width. A release render of the ribbon into an offscreen 160 × 92 bitmap took 0.86 ms median and 2.17 ms p95 over 300 draws after ten warmups. This measures drawing time only. The linked previews use SwiftUI with synthetic state and audio levels.
- The file graph returned 50 entries from a directory of 3,000 files in 0.184 ms median, down from 0.324 ms in the previous implementation. Three new runs of 150 warm queries each had medians between 0.183 and 0.185 ms. The 43% improvement applies to this bounded operation. The listing stayed at 1,176 characters and an estimated 327 tokens.
- Synthesized speech went through the audio converter, recognizer, wake gate and automatic submission into a real native host. “List files” returned a handle for a test file. A follow-up counted two lines. The host rejected the same handle after an external edit. A separate graph test verified refresh and reuse. These requests made zero model calls.

## Live subscription checks

Disposable files and a loopback web form kept the task data synthetic. The six-task run used the signed runtime before installation. All six passed and none attempted screen control.

| Route | Outcomes | Median | Slowest | Model calls | Input / output tokens |
|---|---:|---:|---:|---:|---:|
| Native line count and copy | 2/2 | 61 ms | 106 ms | 0 | 0 / 0 |
| ChatGPT extraction, total, report and browser form | 4/4 | 3.26 s | 4.35 s | 6 | 2,468 / 75 |

A separate installed-app test launched the UI, counted lines locally and answered a follow-up correctly in 4.26 s combined. ChatGPT reported one call, 196 input tokens and 6 output tokens. The subscription did not report a dollar cost. Small controlled tasks cannot establish broad accuracy or typical latency.

## Clocked local speech

Times start at the beginning of the synthetic file, including its leading silence. Capture stop includes the spoken request. The two automatic rows below use the same recording and a 1.9-second pause between clauses.

| Replay | Wake | Capture stopped | Result |
|---|---:|---:|---|
| Continuous command | 2.05 s | 4.03 s | Sessions once |
| Pause after wake | 2.05 s | 4.95 s | Sessions once |
| Other speech before wake | 4.94 s | 6.91 s | Sessions once |
| Automatic, Quick dictation | 1.55 s | 8.65 s | Both clauses in one request, words correct |
| Automatic, Long-form speech | 2.05 s | 8.63 s | Both clauses together, “and” became “Anne” |
| Manual, 8.2-second pause | 2.05 s | 14.53 s | Both clauses together after explicit finish |

Quick dictation is the default. Automatic uses a quiet interval of 1.65 to 4.5 seconds depending on phrase length, stability and unfinished words. Resuming speech extends the wait. Exact local controls can run immediately. A sufficiently long pause can still split a thought. Only finalized input is eligible for execution.

## Reproduce

Use the macOS 26+ SDK, installed English speech assets, Samantha and Daniel system voices and the [project environment](../README.md). These checks use generated audio. The last two commands spend subscription quota.

```sh
app="$HOME/Applications/Infinite.app"
frames=$(mktemp -d)
.venv/bin/python app/scripts/smoke.py "$app"
.venv/bin/python bench/graph.py
INFINITE_BIN="$app/Contents/Resources/runtime/infinite" \
  INFINITE_RENDER_NOTCH="$frames/roster.png" INFINITE_FRAMES=1 INFINITE_FRAME_BENCH=1 \
  app/scripts/check-voice.sh -c release
ffmpeg -framerate 30 -i "$frames/astra-%d.png" -c:v libx264 -crf 15 -pix_fmt yuv420p "$frames/Astra.mp4"
swiftc -parse-as-library app/Sources/Infinite/WindowShelf.swift app/scripts/shelf-smoke.swift -o "$frames/shelf"
"$frames/shelf"
.venv/bin/python bench/live.py --live --cli "$app/Contents/Resources/runtime/infinite" --out "$frames/live.json"
.venv/bin/python bench/mac_app.py --live --app "$app"
```

## Remaining checks

Real-room speech, false activations over time, Bluetooth changes, energy use, live individual AX windows and physical dragging between displays remain unverified. Listening is local and uses energy. Anyone within microphone range can trigger a command. Spoken tasks disable pointer and code execution and require confirmation for changes.
