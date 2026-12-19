# ChatGPT subscription checks

The [plan adapter](../../src/infinite/providers/chatgpt.py) and [shared HTTP transport](../../src/infinite/providers/base.py) now cover these ten changes. [Protocol regressions](../../tests/test_plan_stream.py) use disposable input and mock HTTP responses.

1. **Share model discovery.** Concurrent Settings and automatic model selection issued one catalog request in the fixture. Each account-scoped provider reuses the result for 60 seconds and returns private copies.
2. **Bound metadata requests.** Model discovery uses a 15-second HTTP timeout per network phase. Invalid JSON and malformed catalogs fail before inference. Visible models keep their order, duplicate slugs collapse and bad labels fall back to the model identifier.
3. **Respect Stop before dispatch.** Cancellation skips pending catalog access, token requests, refresh attempts and inference. A waiting caller can leave a busy catalog lock without interrupting the other caller.
4. **Restrict account refresh.** Only an actual HTTP 401 may trigger one refresh. A streamed error containing the text “HTTP 401” caused exactly one POST and no replay.
5. **Keep plan traffic on the configured endpoint.** Catalog and inference requests refuse redirects, including with an injected redirect-following client. Invalid bearer values fail locally.
6. **Surface quota waits safely.** A 429 displays the retry interval when available. The shared parser accepts seconds and HTTP dates and handles malformed values. Plan errors omit raw response bodies and streamed server messages. A rate limit or ambiguous read timeout never starts another plan POST.
7. **Reject mixed or replayed fragments.** Sequence numbers must increase when provided. Message identity, phase, output index and delta type checks catch mismatches before completion.
8. **Check the final answer.** A completed response with errors, incomplete status, empty text or an inconsistent final snapshot fails. A simulated mismatched write left its target absent. Usage-only terminal events remain supported.
9. **Release completed streams promptly.** The event generator closes before yielding the completion, even when the server leaves the connection open. A test observes cleanup without reading beyond the terminal event.
10. **Preserve usage accuracy.** Partial usage retains reported fields and estimates missing text and image counts. Impossible cache values no longer inflate total prompt usage. The receipt marks fallback counts as estimated.

## Evidence and limits

On Python 3.11 and 3.13, 43 new cases and nine existing stream checks passed per interpreter. Run `.venv/bin/python -m pytest -q tests/test_plan_stream.py` for the new cases. This suite uses no credentials or live inference.

In-flight synchronous I/O can remain blocked until the next read or timeout. Issuer-reported usage can be unavailable on interruption. The plan path still rejects unenforceable token and dollar caps. It has no automatic API-key fallback. A same-account model catalog change may take up to one minute to surface.
