# Infinite · voice first

December 19, 2026 • [Decisions](ARCHITECTURE.md) • [Changelog](CHANGELOG.md)

## Design brief

Product — Voice control for several independent tasks while the current app keeps the keyboard.
Character — Precise, understated, responsive.
World — A compact notch that touches the physical edge on an external monitor and flanks the camera on a laptop. The infinity mark lives inside it at rest and comes forward during a request.
Moments — A quiet mark at rest, a moving loop when called, a readable request, then space to work.
Signature — Light travels through a fixed infinity silhouette. The speaker’s level modulates the thickness.

[Before](../docs/audit/notch.png) • Each session repeats a card, ring, status dot and selection color. The focus window opens on first launch and during dictation. A generic waveform competes with a pulsing menu icon. Give each state one primary signal. Keep task text legible, move optional history out of the typing path, and leave actions visible without hover. Design review informed by Unslop by [Damir Sokolovsky](https://x.com/heydamir) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), adapted to native macOS.

[Skydive on Mac](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) anchors controls near the top and separates mic, minimize and stop. [OpenAI's walkthrough](https://learn.chatgpt.com/docs/features/skydive) shows mid-task steering. Borrow that proximity and clarity. Keep screen access and speech separate. Follow [Apple’s motion guidance](https://developer.apple.com/design/human-interface-guidelines/motion) with interruptible transitions, meaningful movement and a still alternative.

## Settings and direct requests · December 19

The supplied sidebar study informed the charcoal surface, light primary action, neutral selection and warm waveform. The mark stays still here so the animated loop remains a sign of activity. The mic check shows measured input and a transient transcript. Check [Voice](Previews/Settings.png), [Accounts](Previews/Accounts.png), [Models](Previews/Models.png), [Agent](Previews/Agent.png) and the [narrow layout](Previews/Settings-compact.png).

Use type weight, alignment and one fine rule between rows to separate controls. [Linear’s redesign](https://linear.app/now/how-we-redesigned-the-linear-ui) informed the reduction in navigation chrome. Keep connection status one click from the relevant page, inspired by [Raycast Settings](https://manual.raycast.com/settings). Use resizable windows and keyboard shortcuts in line with [Apple’s macOS guidance](https://developer.apple.com/design/human-interface-guidelines/designing-for-macos).

1. Resolve whole spoken controls in the app. Wait for the decoder to finalize stable requests and preserve pauses after an incomplete phrase.
2. Resolve direct operations against scoped objects or named destinations in the warm host. Keep navigation consent per request. Read model output as untrusted even after a direct route.
3. Use the selected provider for reasoning. Preserve session-local context. Offer a second Infinite when busy and support explicit or opt-in independent starts.
4. Measure local dispatch, browser handoff, visible outcomes and subscription work separately. Retest Stage Manager with real windows and check identities and bounds after restoration.

## Integration plan

The [100-item list](100-UPGRADES.md) groups changes by surface and includes detailed checks for each group. The desktop app owns the notch and microphone once per account on the Mac. The compact control aligns to the physical top edge. Sessions open below it, while the active transcript stays within the usable screen. For the next release, measure false wakes, Bluetooth recovery, clipping and click targets under crowded menus. Keep the local signing identity through every development install. Test a pair of different builds against the same requirement and verify existing grants after relaunch. [Builds 104 and 105 passed on one Mac](STATUS.md#permissions-across-updates). Test clean installs and upgrades with a separate Developer ID and notarization before public distribution. Treat the move to a release identity as a possible new consent round.

## Delivery order

1. Acquire the per-user lock before starting the UI, hosts or microphone. Follow the working display after two location samples, lock the shelf in place during interaction, and re-evaluate usable bounds on display changes. Store the last dragged position with its display identity. Remove unsolicited focus. Keep explicit typing, history, approval, shortcut and settings routes. A single local microphone controller serves all sessions.
2. Gate English speech locally. Opt in, display the live microphone, discard ambient text, surface a wake immediately, then infer the end of the turn from speech, transcript stability and phrasing. Keep an optional manual mode. Allow editing before dispatch. Make stop, cancel and navigation local. Preserve keyboard drafts and keep approvals explicit.
3. Build the reactive ribbon, compact state, transcript and session list on the existing nonactivating panel. Check the shape, crossing, baseline, contrast, busy state and Reduced Motion with synthetic fixtures.
4. Exercise real local speech with generated audio, negative examples, revisions, cancellation, disabled access, simultaneous hosts, release packaging and task regression checks. Record measured results and gaps.
5. Validate room acoustics, energy, recognition with different speakers, Bluetooth route changes and multi-display motion on hardware. Collect time to first visible wake, last phoneme to submit, missed wakes and false activations per hour. Require independent listening trials before recommending always-on use by default.

## Release constraints

Idle listening and navigation must make zero model calls. No sound or ambient hypothesis goes to a provider. A real request can spend the selected account’s quota. No voice approval, automatic pointer or unrestricted code. Do not auto-grant macOS permissions. A failed recognition must never turn a partial phrase into a task. Keep typed operation usable without a microphone. Disable hands-free in Settings to revert to manual activation.
