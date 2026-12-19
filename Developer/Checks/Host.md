# Host reliability and latency

1. Only a matching integer approval ID and a literal JSON true can authorize a change. A second reply cannot override the first decision.
2. Parking an Infinite revokes outstanding foreground, capture and pointer approvals. Switching back leaves the old review invalid. File approvals stay independent.
3. Replies are accepted only while the agent is asking a question. The host arms the question before emitting it, so an immediate response is safe and an unsolicited response is ignored.
4. Stop wakes pending questions, approvals and desktop waits through a condition variable. A cancellation wins over a simultaneous grant without relying on a polling interval.
5. Preparation has one background worker and one replaceable pending request. During a blocked synthetic lookup, 50 requests produced two lookups, for the first and last requests.
6. Registry creation and Accessibility inspection no longer hold the preparation lock. A new task, cancellation, desktop loss or reset invalidates late work. The prepared registry discards Accessibility target state before reuse and the host checks current targets at submission.
7. An unprepared start skips redundant account and policy reads for a nonexistent cache entry. Unchanged environment updates retain the provider pool and prewarmed registry. Changed settings invalidate both.
8. Follow-ups require an active conversation. A busy reset reports the still-active session. A native-to-model handoff commits both providers together and retains the chosen escalation threshold. A zero step limit makes no model calls.
9. Malformed JSON values no longer terminate the reader. Disconnect cleanup cancels waiting tasks and releases the session even when reading the input pipe raises an exception.
10. Recent history reads the start and final record of each selected log and skips intermediate observations. It handles large Unicode answers, partially written lines and a requested count of zero.

## Checks

Run from the repository root with isolated state. The suite exercises scripted providers and disposable fixtures.

```sh
state=$(mktemp -d)
HOME="$state" INFINITE_HOME="$state/state" TMPDIR="$state" .venv/bin/python -m pytest -q tests/test_host.py tests/test_cascade.py tests/test_host_resilience.py -k 'not live_glance_on_this_mac'
```

The targeted run passed 47 cases. The live Accessibility case was excluded. The tests cover synthetic desktop signals, without moving real windows or invoking a connected subscription. The existing answer protocol carries text only. A client still needs to discard replies from obsolete questions before sending a new response.

For the history benchmark, each of eight local logs contained a start, 1,000 result records with 512 characters each, and an end. After checking equal summaries, 30 alternating samples per implementation gave median times of 23.87 ms before and 0.48 ms after for `Host.runs(8)`. These figures measure local summary retrieval only.
