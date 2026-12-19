# Settings and permission checks

1. **Settings navigation.** Four pages separate Voice, Accounts, Models and Agent. Each opens at the top. Use ⌘1 through ⌘4 or select a tab.
2. **Display fit.** Below 530 points, controls stack under their labels, model fields become vertical and the margins shrink. Long descriptions wrap within the scroll area.
3. **Permission discovery.** Voice opens first and groups microphone, Accessibility, optional screen capture and the running app path. Each permission has a distinct VoiceOver action.
4. **Microphone recovery.** Settings checks permissions on window focus, app activation and after the microphone request. A new grant resumes hands-free only with saved consent and an idle voice controller.
5. **Speech timing.** The send setting describes the selected behavior. The voice status distinguishes startup, listening and a command in progress.
6. **Provider selection.** Accounts shows the current provider, flags Demo as scripted and lets the user select a ready provider. Selection locks during runs and sign-in.
7. **Model and directory changes.** Changing the working folder or active provider's model starts a fresh conversation on the next request. Model fields carry provider-specific accessibility labels.
8. **Budget validation.** Malformed, negative, zero and nonfinite amounts leave the last valid budget in force. Clearing the field deliberately removes the cap.
9. **Key replacement.** Keychain updates in place and only inserts when the item is absent. Canceled removals and failed saves produce inline feedback. Whitespace cannot erase a key.
10. **Draft privacy.** Closing Settings or switching away from an Infinite clears unsaved key drafts. Return saves a valid key from the secure field.

Run the focused Swift tests with the repository's test harness and the filter `settings`. The tests use in-memory mock Keychain calls, disposable defaults and a fake microphone. On hardware, test menu and keyboard navigation, then verify that the same microphone and Accessibility grants survive an update. [Builds 104 and 105](../STATUS.md#permissions-across-updates) cover the update on one Mac. Check VoiceOver and credential migration separately.
