# Browser checks

1. **Target selection.** The default text reader prefers a visible main region, then an article, then the body. One locator replaces up to four separate count calls plus a read. The hidden-main fixture now reads the visible article.
2. **Snapshot privacy.** A local test reproduced plain password values in Playwright’s accessibility output. When a native password input is present the adapter strips inline values before caching or diffing, including custom roles and quoted labels. This also suppresses ordinary inline values on that page. Accessible names remain available.
3. **Page identity.** A new URL, fragment, selector, explicit navigation or back action starts a fresh view. Navigation during an observation discards the mismatched result. Tests cover a hash route, scoped snapshots and interrupted navigation.
4. **Bounded browser history.** Each browser holds only the latest comparison baseline and drops it above 262,144 characters including URL and selector. The oversized-page fixture checks that no baseline remains.
5. **Large-list speed.** Outlines with at least 500 newline separators use linear prefix and suffix comparison. The repeated-list test disables the quadratic matcher and checks both the removed and added button labels.
6. **Prompt cost.** Observations honor the requested compression budget instead of imposing a 2,000-token floor. Diffs include their header in the cost comparison, and only full body observations supersede earlier snapshots. Tests verify the 150-token case and retained baselines.
7. **Accurate commands.** Missing target labels, excess arguments and ambiguous selectors fail before browser startup. Scoped snapshots accept the full-view flag in either position.
8. **Filling editors.** After filling, the adapter verifies editable text as well as input values. A test editor retained the supplied text. A field that rewrote its value returned an uncertain outcome without another submission.
9. **Responsive stop.** Waits check for cancellation between 250 ms slices. A separate check after browser startup prevents a delayed click from being dispatched after Stop. No mutation is automatically retried.
10. **Lifecycle.** Startup failures release the Playwright driver. Close is idempotent and disconnects from externally owned Chromium without closing it. Tests simulate launch failure and attachment with no user browser connection.

## Evidence and limits

Run `.venv/bin/python -m pytest -q tests/test_web_observations.py tests/test_web.py tests/test_responsive.py tests/test_integrity.py -k 'web or browser or attached'`. All 15 selected tests passed with isolated headless Chromium and mocks, including denial of unapproved actions and a single dispatch on ambiguous submission.

A 400-paragraph synthetic page at a requested 150-token budget returned an estimated 95 tokens versus 1,229 under the previous compression floor. A separate 3,000-row outline with one button change produced equal diff text in both implementations. An isolated five-pair run measured 0.87 ms median for the new comparison alone. These exclude browser startup, page retrieval and model latency. Password masking applies to inline accessibility observations, not arbitrary page content, URL parameters, typed commands or page scripts. No external sites, real accounts or user-owned browser sessions were exercised.
