# Graph checks

1. **Targeted discovery.** `objects files [DIR] --name TEXT` matches a literal filename fragment with Unicode normalization and case folding. “Find files matching invoice” takes the local route. The fixture verifies that links, folders and hidden files stay out of results.
2. **Continuation.** Append `--after @50` using the handle returned in `after`. The 115-file fixture enumerated three pages without repeats. A changed folder, changed anchor, mismatched filter or expired handle requires a fresh listing.
3. **Identity.** A file replaced by a different inode gets a new handle even at the same path. Refreshing an in-place edit retains the handle. Both cases are tested.
4. **Eviction.** Successful operations refresh recency. The capacity test reads the oldest of 512 nodes and checks that the next insertion evicts its unused neighbor.
5. **Line counting.** Count LF, CR, CRLF and an unterminated last line correctly. Two-byte test chunks exercise split CRLF sequences and empty input.
6. **Cancellation.** Check during directory scans and both passes of a copy. Tests stop during a search and during verification, then check for partial handles, output and staging debris.
7. **Copy integrity.** Anchor staging, exclusive publication and cleanup to a directory descriptor. Tests exchange the directory or staging entry during copying and check that uncertain publication never returns a verified receipt.
8. **Approval clarity.** Escape embedded line breaks in object names and show resolved destinations through directory links. Changing the link after approval aborts the copy in the test.
9. **Notes discovery.** Skip protected entries before applying the page limit. The simulated Apple Events fixture finds an accessible note after 55 protected notes.
10. **Notes reads.** Use one adapter invocation to verify identity, read plaintext and check the modification time and protection status again. Tests verify the call count and discard text if the note changed mid-read.

## Evidence and scope

Run `.venv/bin/python -m pytest -q tests/test_graph_discovery.py tests/test_objects.py tests/test_integrity.py tests/test_mcp.py`. All 41 checks passed on Python 3.11 and 3.13. Apple Events tests use a JavaScript fixture with a simulated application. No personal apps or files were accessed.

Run `.venv/bin/python bench/graph.py` for disposable 3,000-file measurements. A single targeted match took an estimated 12 output tokens compared with 327 for a 50-item page. The targeted query scans the folder and can take longer. In one alternating run of 400 warm page requests per implementation, median latency was 0.392 ms against 0.431 ms at `458b0a2`. Timing varies with host load.

Continuation rescans the same folder in filesystem order. It checks metadata rather than holding a directory snapshot. Handles expire with the conversation or eviction. Local file identity uses path, device and inode, so a filesystem that recycles an inode can reuse that identity after refresh.
