# Composer and receipts

1. **Review longer drafts.** The command and reply fields grow to four lines. A separate send button supports pointer input and ⌘ Return. Whitespace alone does not enable the button.
2. **Keep controls reachable.** The composer measures its natural content height separately from the window height. On short screens the scroll area yields space before the input or footer.
3. **Fit narrow windows.** Examples reflow into an adaptive grid. The footer prioritizes the provider and confirmation mode, then chooses full or condensed token information when space permits.
4. **Preserve the account during demos.** A sample sends a one-off demo request and keeps the saved account and unfinished draft. A real request after a sample starts a fresh conversation. Covered by `composerDemoKeepsAccountAndDraft`.
5. **Read the request in full.** The run header wraps the submitted text and allows selection. History closes with Escape and returns focus to the draft. The microphone exposes its current action to VoiceOver.
6. **Read from the beginning.** The timeline targets the start of approval commands, questions and answers. Tool progress stops scrolling to the bottom while an action is expanded. Covered by `composerReviewAnchor`.
7. **Disambiguate reviews.** Only a single pending approval can claim the approve or deny keyboard shortcut. Multiple requests keep their own buttons. The full command renders as selectable literal text.
8. **Explain a paused task.** The run displays the operation waiting on desktop access and how to resume it from a tucked session.
9. **Use the result directly.** An explicit Copy answer button and ⇧ ⌘ C copy the complete text with brief visual feedback. Copy and New are above the answer so long output does not push them out of reach.
10. **Make receipts legible.** A compact summary expands into an adaptive grid with input, output, first-action time, cache and cost when reported. History distinguishes native and demo work. Scripted steps count as zero model calls. Covered by `composerReceiptsDoNotImplySpend` and `composerReceiptWrapsWithoutClipping` at 216, 360 and 648 points.

## Checks and limits

Run the composer tests with the project's Swift test setup and `--filter composer`. These checks use synthetic data. Physical keyboard focus, VoiceOver navigation, live display resizing and copying into the system clipboard need interactive validation.
