# Window ownership and concurrent Infinites

1. Recheck the running application and launch date before moving windows. Missing lookups remain retryable and a reused process ID retires the old handle.
2. Recheck Accessibility ownership, writability, full-screen mode and minimized state immediately before dispatch. A stale choice cannot take ownership of a window a user just minimized.
3. Deduplicate repeated selections by handle while preserving distinct windows belonging to the same app.
4. Report a window that disappeared during a tuck as a partial failure. Closed windows drop out harmlessly during restoration.
5. Recover from temporary unknown states by checking the result again within an elapsed-time budget. Send each move at most once.
6. Preserve uncertain Accessibility dispatches for a later restore. A timed-out write can still succeed after the initial request.
7. Reserve selected application IDs across sessions through both tuck and restore. A conflicting stale group is rejected in full before it can move any windows.
8. Drop idle application handles after manual unhide or quit using workspace notifications. A running task still requires **Pull out** to regain desktop control and cannot undo a subsequent user hide.
9. Reject stale requests from closed, reviewing or listening sessions. Prevent closure while questions or desktop waits are pending, including when the run state has already changed.
10. Switch and close Infinites without constructing unused command or settings windows. Repeated shutdown also skips redundant host teardown.

## Verification

The fixtures in `app/Tests/InfiniteTests/WindowOwnershipTests.swift` exercise simulated process identity, stale choices, duplicate selection, uncertain dispatch, conflicting reservations, manual release, admission and shutdown. The existing session tests also cover independent hosts and exact restores. These checks do not manipulate personal windows. Live Accessibility dispatch, actual PID recycling, workspace event delivery and full-screen transitions still need hardware checks. Individual windows manually restored outside Infinite are rechecked on **Pull out**. Only whole-app visibility and process termination are observed automatically.

All nine new fixture tests and three existing session and restore tests passed in an isolated Swift debug build.
