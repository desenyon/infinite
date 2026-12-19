# Voice and floating panel verification

December 18, 2026 · Apple Silicon · macOS 27.2 · local development build

[Before](../docs/audit/notch.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [3.2-second loop](Previews/Astra.mp4)

## Floating build

The [current compact view](Previews/Companion.png) uses a floating 60-point control and a width-limited status label. The [listening view](Previews/Listening.png) adds cancel, edit and send controls. These renders use synthetic text and microphone levels. The [animation](Previews/Astra.mp4) is a 96-frame SwiftUI render.

- The signed bundle passed CLI, MCP, local host and unattended-control smoke checks before moving to ~/Applications. The installer archived both earlier versions, with their original file identities intact.
- The installed app ran as a single accessory process. Its initial control measured 112 × 94 points on the main screen, 12 points beneath the menu bar. Tests checked 144 combinations of placement and panel size using the three connected display geometries plus one constrained display. This was a layout test. Physical dragging across displays remains unverified.
- Accessibility was off at the initial check. The final launch reported Accessibility, Microphone and hands-free listening all enabled. Screen capture, live desktop control and natural room audio were not tested.
- Thirteen Swift tests passed with synthetic speech, rendering and three real hosts enabled. A real subscription follow-up to a native line count verified the expected name in 3.96 s combined from launch, using one model call with 196 input and 6 output tokens. The account did not report dollars. This test explicitly selects ChatGPT regardless of the saved provider.

## Local transcription

Run `swift app/scripts/compare-speech.swift Samantha` and repeat with Daniel. Each voice produced twelve requests with 122 reference words. Both engines detected all 24 wake phrases. Comparing case-folded words after punctuation removal, short dictation produced two word edits and long-form transcription produced five. Four of the latter edits were the digit 2 in place of “two”. Dictation misheard “pull request” twice and transcription once. These results are too small and clean to establish accuracy in real environments.

The default now waits for explicit submission without the previous seven-second start deadline, 840 ms silence threshold or 45-second turn limit. A separate “send it” finishes a request. The optional timed mode waits for four seconds of quiet. Local controls still execute directly. A repeated letter in an interim wake word can show the listening animation but requires an exact final wake phrase for dispatch.

| Clocked local replay | Wake from file start | Capture stopped | Outcome |
|---|---:|---:|---|
| Continuous | 2.05 s | 4.03 s | Sessions once |
| Pause after wake phrase | 2.05 s | 4.94 s | Sessions once |
| Unrelated speech then a request | 4.94 s | 6.91 s | Sessions once |
| Mid-request pause of 8.2 s and a spoken finish | 2.05 s | 14.53 s | Both clauses in one request |

The quick dictation path previously woke at 1.54 s in the continuous fixture. Long-form prioritizes the final transcript and trades some latency. The clocked fixtures replace the physical microphone and command destination. They exercise the native converter, recognizer, gate, silence handling and dispatch. No live ambient audio was read by the tests.

## Reproduce

Run from the repository root with the macOS 26+ SDK, English on-device speech assets, Samantha and Daniel system voices, and the bundled runtime dependencies described in the [README](../README.md).

```sh
INFINITE_BUILD_DIR=build/floating bash app/build.sh
.venv/bin/python app/scripts/smoke.py app/build/floating/Infinite.app
frames=$(mktemp -d)
INFINITE_BIN="$PWD/app/build/floating/Infinite.app/Contents/Resources/runtime/infinite" \
  INFINITE_RENDER_NOTCH="$frames/roster.png" INFINITE_FRAMES=1 app/scripts/check-voice.sh
ffmpeg -framerate 30 -i "$frames/astra-%d.png" -c:v libx264 -crf 15 -pix_fmt yuv420p "$frames/Astra.mp4"
```

For a separate live subscription regression, `.venv/bin/python bench/mac_app.py --live --app app/build/floating/Infinite.app` uses a disposable folder and the connected ChatGPT plan. It consumes account usage.

## Remaining hardware checks

Hands-free requires explicit opt-in and resumes on relaunch. No physical microphone, room recordings, speaker identification, Bluetooth changes, long-duration battery measurements, older macOS voice fallback or live AX-controlled apps were tested. This implementation transcribes locally while armed. Voice activation is not authentication. Require a real-room wake and false-trigger study before considering a broader rollout. If speech fails, verify the microphone and English speech assets, then re-enable listening. Device interruptions drop the incomplete request and attempt up to three reconnects. Typing remains available.
