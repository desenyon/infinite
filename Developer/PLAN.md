# Infinite · voice first

December 18, 2026 • [Decisions](ARCHITECTURE.md) • [Changelog](CHANGELOG.md)

## Design brief

Product — Voice control for several independent tasks while the current app keeps the keyboard.
Character — Precise, understated, responsive.
World — A compact notch that touches the physical edge on an external monitor and flanks the camera on a laptop. The infinity mark lives inside it at rest and comes forward during a request.
Moments — A quiet mark at rest, a moving loop when called, a readable request, then space to work.
Signature — Light travels through a fixed infinity silhouette. The speaker’s level modulates the thickness.

[Before](../docs/audit/notch.png) • Each session repeats a card, ring, status dot and selection color. The focus window opens on first launch and during dictation. A generic waveform competes with a pulsing menu icon. Give each state one primary signal. Keep task text legible, move optional history out of the typing path, and leave actions visible without hover. Design review informed by Unslop by [Damir Sokolovsky](https://x.com/heydamir) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), adapted to native macOS.

[Skydive on Mac](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) anchors controls near the top and separates mic, minimize and stop. [OpenAI's walkthrough](https://learn.chatgpt.com/docs/features/skydive) shows mid-task steering. Borrow that proximity and clarity. Keep screen access and speech separate. Follow [Apple’s motion guidance](https://developer.apple.com/design/human-interface-guidelines/motion) with interruptible transitions, meaningful movement and a still alternative.

## Integration plan

The [100-item list](100-UPGRADES.md) groups changes by surface and includes detailed checks for each group. The desktop app owns the notch and microphone once per account on the Mac. The compact control aligns to the physical top edge. Sessions open below it, while the active transcript stays within the usable screen. For the next release, measure false wakes, Bluetooth recovery, clipping and click targets under crowded menus. Validate the Keychain and Accessibility paths with disposable accounts and documents. Use a stable signing identity for release builds to minimize repeated permission prompts.

## Delivery order

1. Acquire the per-user lock before starting the UI, hosts or microphone. Follow the working display after two location samples, lock the shelf in place during interaction, and re-evaluate usable bounds on display changes. Store the last dragged position with its display identity. Remove unsolicited focus. Keep explicit typing, history, approval, shortcut and settings routes. A single local microphone controller serves all sessions.
2. Gate English speech locally. Opt in, display the live microphone, discard ambient text, surface a wake immediately, then infer the end of the turn from speech, transcript stability and phrasing. Keep an optional manual mode. Allow editing before dispatch. Make stop, cancel and navigation local. Preserve keyboard drafts and keep approvals explicit.
3. Build the reactive ribbon, compact state, transcript and session list on the existing nonactivating panel. Check the shape, crossing, baseline, contrast, busy state and Reduced Motion with synthetic fixtures.
4. Exercise real local speech with generated audio, negative examples, revisions, cancellation, disabled access, simultaneous hosts, release packaging and task regression checks. Record measured results and gaps.
5. Validate room acoustics, energy, recognition with different speakers, Bluetooth route changes and multi-display motion on hardware. Collect time to first visible wake, last phoneme to submit, missed wakes and false activations per hour. Require independent listening trials before recommending always-on use by default.

## Release constraints

Idle listening and navigation must make zero model calls. No sound or ambient hypothesis goes to a provider. A real request can spend the selected account’s quota. No voice approval, automatic pointer or unrestricted code. Do not auto-grant macOS permissions. A failed recognition must never turn a partial phrase into a task. Keep typed operation usable without a microphone. Disable hands-free in Settings to revert to manual activation.
