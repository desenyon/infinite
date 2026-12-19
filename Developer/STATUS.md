# Voice and notch verification

December 18, 2026 · Apple Silicon · macOS 27.2 · local development build

[Before](../docs/audit/notch.png) · [Sessions](Previews/Sessions.png) · [Listening](Previews/Listening.png) · [3.2-second loop](Previews/Astra.mp4)

## What ran

- Built and verified the ad hoc signature of `app/build/voice/Infinite.app`. The bundled runtime passed CLI, MCP, host and unattended-control smoke tests. The older copy in ~/Applications was preserved.
- Launched the new preview and inspected only its window geometry. One 188 × 28 point notch was visible. Infinite was inactive and no keyboard panel was present.
- All 11 Swift tests passed with render fixtures, speech replays and three independent bundled hosts enabled. The renderer produced 96 frames from the live drawing code at 2× resolution with a simulated level and transcript. The video plays at 30 fps. Display refresh, GPU time and microphone responsiveness require separate measurements.
- Python 3.13 and 3.11 each passed 148 tests. The Accessibility-dependent test skipped, and the clipboard round trip was deselected to avoid overwriting the user's clipboard.
- The bundled app correctly counted three lines locally and answered a follow-up via the connected ChatGPT plan in 4.00 seconds combined from launch. One model call reported 195 input and 6 output tokens, with zero cache tokens. Pricing and subscription quota impact were unavailable. This ran via the scripted app input, separately from speech recognition.

## Wake latency

Synthetic English AIFF clips played through the production converter, Apple SpeechAnalyzer, wake gate, audio meter and endpoint logic at audio speed. The test replaces the microphone and command destination. The request in each clip was “show my sessions”. Times measure from the start of the file, including lead-in silence. The endpoint is when capture stops, before dispatch.

| Input | Wake | Endpoint | Result |
|---|---:|---:|---|
| Samantha, continuous | 1.54 s | 3.34 s | Open sessions once |
| Daniel, pause after the wake phrase | 1.55 s | 4.78 s | Open sessions once |
| Samantha, unrelated speech and a pause before the request | 5.13 s | 6.93 s | Open sessions once |
| Request without wake phrase, separate file replay | — | — | Ignored |

The first continuous replay using SpeechTranscriber took 4.05 s to wake and 5.02 s to stop capture. An intermediate transcript misspelled “Infinite” until finalization. Short dictation produced the correct word earlier. The wake phrase ends near 1.07 s on the continuous clip using a −43 dB silence threshold. The new gate therefore opened about 0.47 s later. This is a small regression fixture, insufficient to establish real-world accuracy. Clipping the start of the phrase caused a miss in an exploratory file test.

## Reproduce

Run from the repository root with the macOS 26+ SDK, English on-device speech assets, Samantha and Daniel system voices, and the bundled runtime dependencies described in the [README](../README.md).

```sh
INFINITE_BUILD_DIR=build/voice bash app/build.sh
.venv/bin/python app/scripts/smoke.py app/build/voice/Infinite.app
frames=$(mktemp -d)
INFINITE_BIN="$PWD/app/build/voice/Infinite.app/Contents/Resources/runtime/infinite" \
  INFINITE_RENDER_NOTCH="$frames/roster.png" INFINITE_FRAMES=1 app/scripts/check-voice.sh
ffmpeg -framerate 30 -i "$frames/astra-%d.png" -c:v libx264 -crf 15 -pix_fmt yuv420p "$frames/Astra.mp4"
```

For a separate live subscription regression, `.venv/bin/python bench/mac_app.py --live --app app/build/voice/Infinite.app` uses a disposable folder and the connected ChatGPT plan. It consumes account usage.

## Remaining hardware checks

The preview leaves hands-free off until enabled. No physical microphone, room recordings, speaker identification, Bluetooth changes, long-duration battery measurements, older macOS voice fallback or live AX-controlled apps were tested. This implementation transcribes locally while armed. Voice activation is not authentication. Require a real-room wake and false-trigger study before considering a broader rollout. If speech fails, verify the microphone and English speech assets, then re-enable listening. Device interruptions disable hands-free. Typing remains available.
