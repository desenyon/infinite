# Changes

## 2026-12-18 · Voice-first design

- Audited focus, session density, speech routing, provider preparation and the Swift/Python boundary.
- Defined the [delivery plan](PLAN.md) and [architecture decisions](ARCHITECTURE.md).

### Local voice path

- Removed first-launch and hold-to-talk focus requests. Tap ⌥ Space for the keyboard, hold to speak.
- Added opt-in, on-device English wake detection, partial revision handling, final-only dispatch, cancellation and local session commands.
- Forced confirmation mode and disabled pointer, arbitrary code and frontmost-app context for spoken submissions. Kept typed drafts intact.
- Replayed synthetic Daniel and Samantha speech through the native converter and recognizer. Both produced the expected local command. A command without the wake phrase stayed idle.
