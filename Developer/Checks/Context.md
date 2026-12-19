# Context and output budgets

The [conversation history](../../src/infinite/history.py) and [command compressor](../../src/infinite/compress.py) use local computation. These changes add no model calls, system prompt text or persistent transcript storage.

1. **Reuse token estimates.** Each turn holds its own estimated cost. Editing a tail, pruning an image or changing an observation invalidates that turn. Unchanged turns avoid repeated rendering and tokenization.
2. **Fold pairs in a single pass.** Compaction tracks remaining turn costs and removes one prefix. A 300-step regression bounds token counting calls and compares the result with a fresh estimate.
3. **Keep the user's full constraints.** Earlier clarification text, later requests and stop instructions survive folding even after a failure note or beyond the former 300-character cutoff.
4. **Check follow-up budgets before inference.** A series of local tasks can accumulate results without any model steps. The next follow-up triggers the budget check. A request following an interrupted first turn preserves alternating message roles.
5. **Keep the newest images.** The cap works across several screenshots in one block, several blocks in a turn and multiple turns. A zero-image limit removes images immediately.
6. **Distinguish replacement from a partial observation.** Same-batch successes can supersede old evidence. Diffs and failed commands cannot supersede their baseline. File ranges sharing a start point and screenshots sharing a key with OCR stay distinct.
7. **Bound old minified results.** Long single-line outputs retain the beginning and end with a visible trim marker. A larger summary never replaces a smaller result.
8. **Enforce estimated output ceilings.** Markers and joins count towards the command output budget. Zero and tiny budgets work with Unicode. An oversized warning no longer excludes every subsequent diagnostic from consideration.
9. **Keep distinct log entries distinct.** Compare lines before clipping. Collapse changing counters only for ordinary transfer progress. Changing failure codes survive. Plain lines skip unnecessary shape generation, and leading blank lines are removed in one pass.
10. **Keep terminal state in sampled JSON.** When the array sample holds at least two records, include the last record alongside the first and a count of skipped items.

## Evidence and limits

Run `.venv/bin/python -m pytest -q tests/test_context_budget.py tests/test_agent.py tests/test_core.py tests/test_cascade.py`. Python 3.11 and 3.13 each passed all 55 selected cases, including the [new regressions](../../tests/test_context_budget.py). An additional local stress check varied Unicode, line size and token limits from 0 through 200 across 1,000 synthetic samples. All stayed within the estimated ceiling. One marker-heavy 160-token fixture fell from 169 to 140 estimated tokens.

A synthetic benchmark compared commit `7b54aa8` and the working revision in both run orders. Each range spans two medians of five runs on a busy development Mac. The history used 300 assistant/result pairs with 22 short log entries per result. The compaction budget was 4,000 estimated tokens.

| Local operation | Before | After |
|---|---:|---:|
| Estimate the same history 100 times | 189–229 ms | 2.7–6.3 ms |
| Build and compact the history | 353–658 ms | 1.3–3.1 ms |
| Compress 10,000 synthetic log lines | 172–265 ms | 110–114 ms |

These timings are sensitive to concurrent builds. The test used the bundled character-based estimator. Actual provider usage can differ. The history target remains soft because the original task, user constraints and most recent turns can exceed it. Compacted output is lossy. Refresh a full observation when earlier details are needed.
