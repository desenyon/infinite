# Voice and audio reliability

1. **Honor late cancellation and mute.** Voice checks final corrections while draining capture, including a command ending in “Never mind.” The dictation editor still accepts those words as text. Covered by `lateFinalControls`.
2. **Reject an incomplete instruction.** VoiceGate remembers when a partial qualifier disappears without a replacement. A local retry notice replaces submission of the earlier prefix. Covered by `withdrawnFinalNeverSendsPrefix`.
3. **Propagate dropped audio.** SpeechInput closes the analyzer stream with an error on a conversion failure or full buffer. The tap also reports the failure directly. `voiceBoundaries` covers an interrupted turn. Physical overload remains untested.
4. **Retire obsolete microphone starts.** A replaced input cannot start late. Synchronous cancellation callbacks see the old source detached. Covered by `replacingAnInputBeforeStartup`.
5. **Meter every channel.** Accelerate computes RMS across the full sample buffer and takes the loudest finite channel. `stereoMeterHandlesSparseRightChannel` covers sparse pulses missed by the previous stride.
6. **Adapt to quiet speech.** The floor learns room noise before activation and admits lower levels in quiet environments. `quietSpeechExtendsCapture` tests a resumed phrase below the previous threshold.
7. **Separate recognizer delay from silence.** A changed partial gets an 850 ms stability window. Repeated identical partials leave the timer intact. `clockedSpeech` exercises both recognizers with a mid-request pause.
8. **Wait for unfinished clauses.** Automatic timing allows longer pauses after “unless,” “without,” “except” and other continuations, plus trailing colons, dashes and ellipses. Covered by `exactLocalControlsAndIncompletePhrases`.
9. **Route more exact controls locally.** Session selection, restoration and navigation accept polite variants. Requests with additional qualifiers retain their original wording. Covered by `exactLocalControlsAndIncompletePhrases`.
10. **Recover across device changes.** Audio engine startup failures enter bounded reconnect handling. Thirty seconds of stable listening restores the retry budget. `voiceBoundaries` exercises interruption handling. Live route changes and prolonged Bluetooth use remain untested.

Run `app/scripts/check-voice.sh -c release` on macOS with the English speech assets installed. Synthesized recordings test recognition and timing. Real-room accuracy, false wake rate and hardware-specific thresholds still need human trials.
