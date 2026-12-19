# Changes

## 2026-12-18 · Voice-first design

- Audited focus, session density, speech routing, provider preparation and the Swift/Python boundary.
- Defined the [delivery plan](PLAN.md) and [architecture decisions](ARCHITECTURE.md).

### Local voice path

- Removed first-launch and hold-to-talk focus requests. Tap ⌥ Space for the keyboard, hold to speak.
- Added opt-in, on-device English wake detection, partial revision handling, final-only dispatch, cancellation and local session commands.
- Forced confirmation mode and disabled pointer, arbitrary code and frontmost-app context for spoken submissions. Kept typed drafts intact.
- Replayed synthetic Daniel and Samantha speech through the native converter and recognizer. Both produced the expected local command. A command without the wake phrase stayed idle.

### Notch and motion

- Added [Astra](Previews/Astra.mp4), a hand-drawn parametric braid driven by time and microphone level, plus a still Reduce Motion path. Fixed seams at both outer tangents after inspecting rendered frames.
- Added a nonactivating voice surface with the live command, session, provider, cancel and finish. The menu icon no longer runs a separate opacity timer.
- Flattened the [session list](Previews/Sessions.png) into aligned rows. Added speech, keyboard and hands-free controls. Creating an Infinite from the notch keeps it there.
- Moved recent tasks and examples behind ⌘ R in the composer. Kept all permission controls in Settings.

### Clocked speech and focus fixes

- Added a reproducible, microphone-free stream test. Measured a delayed wake from the long-form engine and switched to Apple short dictation where installed. Kept the long-form fallback.
- Used speech level plus transcript stability to avoid a second full pause after the recognizer finishes.
- Removed the automatic keyboard window from scripted runs. Added a no-preparation dictation path and show the effective confirmation policy during spoken runs.

### Preview validation

- Verified the signed development build, isolated native and ChatGPT app run, speech replays and inactive launch. Recorded the measured delays, token counts and remaining hardware checks in [Status](STATUS.md).
