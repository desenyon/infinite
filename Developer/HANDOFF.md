# Infinite · next session

Saved December 19, 2026 · [Mac verification](STATUS.md) · [Actions](https://github.com/desenyon/infinite/actions/workflows/ci.yml) · [Plan](PLAN.md) · [Changes](CHANGELOG.md)

**Start with quiet speech.** The Mac is still running build **105** (`145f53a`). The additional timing correction is in `5bdb7c2`. It passed five focused Swift tests and a staged build smoke check. It has **not** been installed or tested with a person speaking. That temporary package was retired. A new build number follows the Git commit count.

## Failures to revisit first

| Symptom | Evidence and change | Next check |
| --- | --- | --- |
| Quiet speech could finish too soon | [GitHub run 50467290385](https://github.com/desenyon/infinite/actions/runs/50467290385) passed Python 3.11 and failed the Swift step on 3.13. `automaticInterruptions` and `quietSpeechExtendsCapture` were already finishing after the pause. Both failed locally with 1.1 s before the first word. Without a meter crossing or a partial result, the timer counted time from microphone activation. `5bdb7c2` uses changed transcript timing until a sound is detected. | Check the [follow-up run](https://github.com/desenyon/infinite/actions/runs/50467615472) and latest `main` run. Test a delayed first word, quiet resumption, several pauses, and a correction during finalization. Verify exactly one complete request and no discarded qualifier. |
| A session command waited on ChatGPT, then the next request went nowhere | “Show me my sessions” was missed by the local grammar. The first host stayed busy. It now opens the drawer locally and independent requests can start a second session. A live retry took about 1.32 s from the last sound. | Repeat while one session is waiting for review. Check that a duplicate stays in the original session and that cancellation only stops its target. |
| Chrome lookup and a news request felt slow | Chrome reached review in 1.39 s and finished in 17.91 s including approval. This preceded hands-off mode. A 29.03 s news task spent 9,519 tokens and three reviews reading an article. The new route took 195 ms to hand a visible search to the browser. | Time a fresh hands-off Chrome trial. Distinguish browser handoff from a loaded page and an actual article answer. Never include a profile URL in logs. |
| Long-form speech substituted “Anne” for “and” | Quick dictation preserved the two clauses in the same generated recording. The tuning voices are synthetic and the live sample is small. | Compare both recognizers on fresh speech, including low input levels, Bluetooth switching, noise, false wakes and long pauses. Keep raw audio and personal transcripts out of Git. |
| Stage Manager reported a failed minimize even when the windows were tucked | Under load, independent timeouts expired during animations. `97d9da1` sends each minimize once and verifies the group together. Build 105 passed across three real displays with matching window IDs and bounds. | Repeat under compiler load, with different Spaces and full-screen windows. Physical cursor handoff and dragging across monitors still need a manual check. |
| macOS asked again after rebuilds | Ad hoc signatures changed between builds. A local signing key and installer checks now preserve the identity. The user granted Microphone and Accessibility on 104. Both survived the upgrade to 105 and hands-free resumed. | Keep the same identity. Do not reset privacy settings, rotate the key or request another round just for testing. Check the running path and diagnostic first. |

## Start on the Mac

1. Check `git status -sb` and the latest `main` checks. The development branch was `codex/agent-native`. Review [the timing change](https://github.com/desenyon/infinite/commit/5bdb7c2) before blaming a result on the new code.
2. Open **∞ → Settings → Voice** to check the build and permissions. The installed copy is `~/Applications/Infinite.app`. The checkout's `app/build/Infinite.app` is a symlink. One running accessory app is expected. The last observed setup used ChatGPT, Automatic, Quick dictation, hands-free, hands-off navigation and parallel voice. Screen Recording is optional.
3. Run the focused tests below and the [release speech checks](STATUS.md#reproduce). Check for active sessions and restore tucked windows before quitting for an update. Reuse the existing Keychain identity. If the installer refuses a missing signer, investigate the original key first.
4. After updating, verify the single owner, both permission indicators, and listening. Start with **Mic check**, which never submits a task. Test real commands with a willing speaker. Record timing and expected outcomes separately from model usage.

```sh
swift test --package-path app -Xswiftc -plugin-path \
  -Xswiftc "$(dirname "$(xcrun --find swift)")/../lib/swift/host/plugins/testing" \
  --filter 'automaticInterruptions|quietSpeechExtendsCapture|earlyFlushRequiresMatchingFinal'
# Only after quitting the idle app, when ready to test the update
bash app/build.sh --install
open "$HOME/Applications/Infinite.app" --args --settings --permission-status
.venv/bin/python app/scripts/check-instance.py
```

## Baseline to preserve

- Build 105 passed 71 release Swift tests with generated audio and the installed host. Both Python versions passed 322 tests each. The standalone Python process had no Accessibility grant and the clipboard test was deliberately excluded. All 60 offline cases passed. The unprivileged CI suite skips optional audio, rendering and installed-host checks.
- All 150 warm graph turns passed without model calls. The seven subscription and two native tasks met their fixture expectations. The subscription reported tokens and no per-task dollar price. [Full data and limits](STATUS.md)
- One app owns the notch. Eight duplicate launches left the owner unchanged. All three test windows minimized in 585 ms and restored in 2.57 s. [Reproduce the display test](STATUS.md#physical-display-check)
- Voice has no pointer, unrestricted code execution or approval path. Navigation consent applies to supported direct requests only. Keep the typed cursor fallback gated. Developer ID signing, notarization, power measurements and wider speech trials remain open before distribution.
