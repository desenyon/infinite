# Changes

## 2026-12-19 · Quiet speech follow-up

- Fixed early completion when an opening pause preceded a quiet first phrase. Reproduced both CI failures with a delayed first word. Five focused tests and the staged app smoke check passed. The installed build 105 predates this change. [Handoff and outstanding checks](HANDOFF.md)
- Refreshed the [README](../README.md) with the native Astra mark, setup steps, permission guidance and measured results. Moved the full operating reference to the [user guide](../docs/guide.md).

## 2026-12-19 · Permissions across updates

- Reuse one local signing identity per Mac. Refuse an update that would change the configured identity. Keep the previous bundle on verification failure.
- Resume hands-free on an ordinary launch only when the user enabled it and macOS still grants microphone access. Show the running build and location together in Voice settings.
- Verified that Microphone and Accessibility persisted from build 104 to 105, including hands-free startup. Tested the updated window shelf on all three displays. [Results](STATUS.md#permissions-across-updates)

## 2026-12-19 · Live voice and three displays

- Route conversational session requests and window controls locally. Finalize stable local navigation earlier, preserve thinking pauses, and reject a changed intent during an early flush.
- Preview questions and results for voice tasks. Start an independent task with “in a new Infinite” or opt in to automatic parallel searches and launches. Keep the voice restrictions in every session.
- Open the LinkedIn self-profile shortcut in a new Chrome tab. Check only that tab’s destination. Keep personal profile identifiers out of receipts.
- Add opt-in hands-off navigation. Resolve explicit searches, app launches and the self-profile shortcut before inference. Keep policy overrides and scope permission to the current user request.
- Look up exact names without enumerating a directory. Continue a file listing, summarize a page, rank files and compare observed metadata locally. Reject stale handles.
- Rebuild [Settings](Previews/Settings.png) with a collapsible sidebar, keyboard navigation, live connection states, a narrow layout and an isolated mic check. Use a single native pop-up menu per choice. Test actual option selection and render all four pages at three widths with synthetic data.
- Identify windows by display, keep the notch available across Stage Manager sets and offer **Show** when an app returns as a thumbnail. Dispatch each selected window minimization once, then verify the group against a shared animation deadline.
- Add opt-in timing events and a physical display check using disposable windows. See [verification](STATUS.md).

## 2026-12-18 · Physical top edge and 100 improvements

- [Full list](100-UPGRADES.md) with ten changes in each of ten areas and links to verification notes.
- Aligned the notch to the physical top of each display. The camera divides the controls on supported laptops. Pin or hide the notch from its context menu.
- Verified real app visibility after a hide or restore request. The three-app check exposed a false return from AppKit even when the hide succeeded.
- Extended automatic speech, approvals, native discovery, browser observations, history budgets, ChatGPT streaming and the shared host. Added adaptive settings, composer and receipts.

## 2026-12-18 · Single-instance desktop and flowing Astra

- Made one desktop owner responsible for hosts, windows and the microphone. Direct launches now honor the same lock. Development install swaps in one verified bundle and links the build path to it.
- Moved the idle infinity into the shelf. Added monitor handoff, adaptive layout, a shaded flowing loop and offscreen UI tests.
- Tuned local dictation vocabulary on three synthetic voices. Added read-only spoken graph references and validated opened file identity before streaming.
- Recorded the installed build’s [checks and timing](STATUS.md), including slower subscription tasks.

## 2026-12-18 · Automatic turns and the window shelf

- Added a [small notch](Previews/Notch.png) that shows tucked items and opens the [Infinites list](Previews/Sessions.png). The list supports creating, switching, stopping, tucking and restoring. The floating mark stays independently draggable.
- Replaced the orb with a [fixed infinity silhouette](Previews/Astra.mp4). Light moves within the loop. The [transcript](Previews/Listening.png) reserves space for cancel, edit and send before laying out the text. Removed an unused panel notification.
- Made Quick dictation and Automatic the defaults. Silence, resumed speech and unfinished phrases affect timing. Manual submission remains available for longer pauses.
- Reused directory entry metadata in the file graph. Added a local route for spoken “list files” and a test from clocked audio through a real host to a stale file reference.
- Added a release-mode path to the voice test script. Recorded [measurements and limitations](STATUS.md) for the installed app, three sessions, three disposable apps, the graph and live ChatGPT tasks.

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

### Floating control and persistent speech

- Added a draggable control, compact task title and stop button. The panel remembers placement, avoids the menu bar and Dock, and expands within the current display. Right-click the menu bar icon for **Center Infinite**.
- Added transcript review, user-selectable recognition, manual submission and a four-second quiet timer. Added audio interruption recovery and a stricter check against “do not send it”.
- Added real-time tests with an 8.2-second pause, a two-voice comparison script, and geometry tests covering 144 cases.
- Added a running-copy path and permission controls to Settings. The installer moves the signed app and archives older builds. Launching with `--permission-status` reports the installed copy’s permission state without printing audio, text or credentials.
