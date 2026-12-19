"""Deterministic context checks. No providers, network or desktop state."""
from __future__ import annotations

import pytest

from infinite import compress, prompts, tokens
from infinite.history import Block, History
from infinite.tools import Image


def pair(history, *blocks, tail=""):
    history.add_assistant("\n".join(b.command for b in blocks) or "ask clarify")
    history.add_results(list(blocks), tail)


def uncached(history):
    msgs = history.render()
    return tokens.count(msgs[0].text) + sum(
        4 + tokens.count(m.text) + sum(tokens.image_tokens(i.width, i.height, history.image_provider)
                                        for i in m.images) for m in msgs[1:])


def test_cached_turn_costs_are_local_and_invalidated(monkeypatch):
    h = History("Task", budget=300, keep_recent=2)
    pair(h, Block(1, "read A", "event\n" * 50))
    assert h.estimate() == uncached(h)
    calls = []
    count = tokens.count
    monkeypatch.setattr(tokens, "count", lambda text: calls.append(text) or count(text))
    h.estimate()
    assert calls == ["Task"]
    h.add_user("Clarification")
    assert h.estimate() == uncached(h)
    for i in range(30):
        pair(h, Block(1, f"report {i}", "data " * 200))
    stats = h.maybe_compact()
    assert stats["folded_turns"] > 0
    assert h.estimate() == stats["after"] == uncached(h)


def test_multiple_images_per_turn_keep_newest_across_blocks():
    h = History("t", max_images=2)
    images = [Image(str(i), "image/png", 64, 64) for i in range(6)]
    pair(h, Block(1, "screen", "old", images=images[:1]))
    h.estimate()
    pair(h, Block(1, "screen", "first", images=images[1:3]),
         Block(2, "screen", "last", images=images[3:]))
    assert [i for m in h.render() for i in m.images] == images[-2:]
    assert h.estimate() == uncached(h)
    disabled = History("t", max_images=0)
    pair(disabled, Block(1, "screen", "new", images=images[:1]))
    assert not disabled.render()[-1].images


def test_followup_instructions_stop_and_clarification_survive_folding():
    h = History("Original constraint", budget=500, keep_recent=2)
    clarification = "[user] " + "yes, " * 100 + "except the shared folder"
    pair(h, tail="[batch stopped at failure]\n" + clarification)
    stop = "Stop. Do not retry without a new request and inspection."
    pair(h, Block(1, "edit", "ambiguous", False), tail=stop)
    task = prompts.follow_up("Scope only " + "this folder " * 65 + "and never publish.")
    h.add_user(task)
    for i in range(12):
        pair(h, Block(1, "read", "entry\n" * 80))
    h.maybe_compact()
    text = h.first_message()
    assert text.startswith("Original constraint")
    assert text.index(clarification) < text.index(stop) < text.index(task)
    assert len(h.turns) == 2


def test_native_followup_compacts_without_prior_model_step():
    h = History("task", budget=500)
    for i in range(30):
        pair(h, Block(1, "objects files", "listing " * 100))
    request = prompts.follow_up("count lines in object number one")
    h.add_user(request)
    assert h.sweeps == 1
    assert h.render()[-1].text.endswith(request)
    assert h.estimate() == uncached(h)


@pytest.mark.parametrize("result,success", [
    ("clicked\n[diff vs last snapshot]\n+ done", True),
    ("[tab screen diff]\n- missing", True),
    ("timeout", False),
])
def test_diffs_and_failures_cannot_replace_full_snapshot(result, success):
    h = History("task", budget=1)
    pair(h, Block(1, "observe", "important baseline", stale_key="view"))
    pair(h, Block(1, "observe", result, ok=success, stale_key="view"))
    assert h.maybe_compact()["superseded"] == 0
    assert "important baseline" in h.render()[2].text


def test_same_batch_observations_replace_only_successes():
    h = History("task", budget=1)
    pair(h, Block(1, "observe", "first view", stale_key="view"),
         Block(2, "observe", "timeout", ok=False, stale_key="view"),
         Block(3, "observe", "latest view", stale_key="view"))
    assert h.maybe_compact()["superseded"] == 1
    text = h.render()[-1].text
    assert "first view" not in text and "timeout" in text and "latest view" in text


def test_old_minified_line_retains_ends_and_shrinks():
    h = History("task", budget=1000, keep_recent=2)
    pair(h, Block(1, "read", "START" + "x" * 20000 + "END"))
    pair(h, Block(1, "read", "preserve me"))
    stats = h.maybe_compact()
    assert stats["trimmed"] == 1 and stats["after"] <= h.target
    assert "START" in h.render()[2].text and "END" in h.render()[2].text


def test_transfer_warnings_and_long_distinct_rows_remain_distinct():
    rows = [f"Downloading batch failed E{i}" for i in (401, 503, 409)]
    assert compress.collapse_runs(rows) == rows
    long = ["s" * 100 + str(i) + "x" * 100 for i in range(5)]
    assert "×5" not in compress.compress("\n".join(long), max_line=80)


def test_oversized_warning_does_not_mask_following_diagnostic():
    rows = [f"line {i} start" for i in range(500)]
    rows[100] = "Warning " + "y" * 380
    rows[101] = "Fatal code E485"
    text = compress.compress("\n".join(rows), budget=200)
    assert "Fatal code E485" in text
    assert text.startswith(rows[0]) and text.endswith(rows[-1])
    assert tokens.count(text) <= 200


@pytest.mark.parametrize("text", [
    "entry " * 1000,
    "\n".join(("a\n" * 8) + "WARNING: wrong" for i in range(80)),
    "💬漢字\n" * 300,
    " " * 10000 + "\n" * 5000 + "error",
])
def test_budget_includes_markers_and_tiny_limits(text):
    for budget in (0, 1, 4, 15, 16, 28, 50, 160):
        out = compress.compress(text, budget=budget)
        assert tokens.count(out) <= budget
        if budget == 0:
            assert out == ""
    for length in range(40):
        assert len(compress.clip_line(text, length)) <= length


def test_followup_after_interrupted_request_preserves_user_roles():
    h = History("Original")
    h.add_user(prompts.follow_up("Start over"))
    assert len(h.render()) == 1 and h.render()[0].role == "user"
    assert h.render()[0].text.startswith("Original") and h.render()[0].text.endswith("Start over")


def test_different_file_ranges_and_ocr_are_not_superseded():
    h = History("task", budget=1)
    image = Image("A", "image/png", 10, 10)
    pair(h, Block(1, "read data 1:8", "first eight lines", stale_key="read:data:1"),
         Block(2, "screen shot", "image", images=[image], stale_key="screen"))
    pair(h, Block(1, "read data 1:2", "first two lines", stale_key="read:data:1"),
         Block(2, "screen ocr", "words", stale_key="screen"))
    assert h.maybe_compact()["superseded"] == 0
    assert h.render()[2].images == [image]


def test_sampled_json_retains_terminal_state():
    import json

    rows = [{"progress": i} for i in range(100)] + [{"state": "cancelled"}]
    result = json.loads(compress.compress(json.dumps(rows), budget=150))
    assert result[0] == rows[0] and result[-1] == rows[-1]
    assert "more" in result[-2]


def test_upload_status_error_is_not_an_ordinary_progress_update():
    rows = [f"Uploading request {i} status {code}" for i, code in enumerate((200, 503, 200))]
    assert compress.collapse_runs(rows) == rows


def test_folding_work_scales_with_turn_count(monkeypatch):
    h = History("task", budget=600)
    for i in range(300):
        pair(h, Block(1, f"read {i}", "event\n" * 32))
    calls = 0
    count = tokens.count

    def measured(text):
        nonlocal calls
        calls += 1
        return count(text)

    monkeypatch.setattr(tokens, "count", measured)
    stats = h.maybe_compact()
    assert stats["folded_turns"] > 100
    assert calls < 300 * 10
    assert stats["after"] == uncached(h)
