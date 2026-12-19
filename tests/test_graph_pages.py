"""Zero-model graph queries on temporary files only."""
import os

import pytest

from infinite.agent import Agent
from infinite.policy import Policy
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets, objects


@pytest.fixture
def reg(tmp_path):
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path), confirm=True))
    yield registry
    registry.close()


def ask(reg, task):
    action = objects.resolve_request(task)
    assert action is not None
    return reg.execute(action)


def test_pages_preserve_filter_and_never_treat_a_page_as_the_directory(reg, tmp_path):
    for n in range(55):
        (tmp_path / f"Alpha-{n}.txt").write_text("a")
    (tmp_path / "another.txt").write_text("missing")
    first = ask(reg, 'Find files matching "ALPHA".')
    count = ask(reg, "How many files are shown?")
    assert count.verified and count.data == {"count": 50, "more": True}
    assert "more available" in count.text
    assert ask(reg, "Total size of the listed files.").data["bytes"] == 50
    next_page = ask(reg, "Show me the next page of files.")
    assert next_page.verified and len(next_page.data["items"]) == 5
    files = first.data["items"] + next_page.data["items"]
    assert len({f["ref"] for f in files}) == 55 and all("Alpha-" in f["name"] for f in files)
    assert ask(reg, "Count listed files").data == {"count": 5, "more": False}
    tied = ask(reg, "Show me the smallest shown file")
    assert len(tied.data["refs"]) == 5 and "5 tied" in tied.text and tied.data["bytes"] == 1
    assert not ask(reg, "List next files").ok
    assert not ask(reg, "How many files were listed?").ok


def test_local_followups_are_verbatim_and_model_free(reg, tmp_path):
    (tmp_path / "Small.txt").write_bytes(b"1")
    large = tmp_path / "Large.txt"
    large.write_bytes(b"1234")
    os.utime(large, (1, 1))
    provider = Fake([])
    agent = Agent(provider, reg, state_dir=str(tmp_path / ".state"))
    assert agent.run("List files").status == "done"
    for query, expected in (
        ("Which of the listed files is largest?", "Large.txt"),
        ("What is the smallest listed file?", "Small.txt"),
        ("Which listed file is the newest?", "Small.txt"),
        ("Show me the oldest shown file", "Large.txt"),
        ("What is the combined size of the listed files?", "5 bytes"),
        ("How many files were shown?", "2 files"),
        ("How big is object number one?", "bytes"),
    ):
        result = agent.run(query, follow_up=True)
        assert result.status == "done" and expected in result.answer and result.cost == 0
    # A new conversation cannot resolve the previous observation.
    assert agent.run("Count the listed files").status == "error"
    assert not provider.calls


def test_direct_lookup_does_not_enumerate_or_read_contents(reg, tmp_path, monkeypatch):
    name = "Sample File.txt"
    (tmp_path / name).write_bytes(b"abcdefgh")
    (tmp_path / ("Another " + name)).touch()
    (tmp_path / "link").symlink_to(name)
    (tmp_path / "folder").mkdir()
    monkeypatch.setattr(objects.os, "scandir", lambda *_: pytest.fail("unexpected directory enumeration"))
    monkeypatch.setattr(objects.os, "open", lambda *_: pytest.fail("unexpected file open"))
    receipt = ask(reg, 'Find the file named "Sample File.txt".')
    assert receipt.verified and receipt.data["items"][0]["name"] == name
    assert ask(reg, "Size of object @1").data == {"bytes": 8, "ref": "@1"}
    assert ask(reg, "What is the size of object #1?").text.startswith("8 bytes")
    for target in ("link", "folder", "missing"):
        assert not ask(reg, "Find file named " + target).ok
        assert not ask(reg, "How many files are listed?").ok


@pytest.mark.parametrize("change", ["replace", "edit", "remove", "symlink", "add", "evict", "cancel"])
def test_summary_rejects_stale_or_cancelled_results(reg, tmp_path, change):
    file = tmp_path / "original"
    file.write_bytes(b"x")
    assert ask(reg, "Show me the files").ok
    if change == "replace":
        other = tmp_path / "replacement"
        other.write_bytes(b"x")
        other.replace(file)
    elif change == "edit":
        file.write_bytes(b"longer")
    elif change == "remove":
        file.unlink()
    elif change == "symlink":
        file.unlink()
        file.symlink_to("other")
    elif change == "add":
        (tmp_path / "new").touch()
    elif change == "evict":
        for n in range(512):
            objects.graph(reg.ctx).observe(objects.Node("notes", "", {"id": n, "parent": "p"}))
    else:
        reg.ctx.cancelled = lambda: True
    assert not ask(reg, "Which listed file is largest?").ok
    if change != "add":
        assert not ask(reg, "Size of object one").ok


def test_empty_page_and_app_observation_invalidate_previous_scope(reg, tmp_path, monkeypatch):
    ask(reg, "List files")
    assert ask(reg, "How many files are listed?").data["count"] == 0
    assert ask(reg, "Total size of listed files").data["bytes"] == 0
    assert not ask(reg, "Which listed file is smallest?").ok
    monkeypatch.setattr(objects, "app_rows", lambda *_: [dict(id="1", parent="x", name="Stub")])
    assert ask(reg, "find notes Stub").ok
    assert not ask(reg, "Count listed files").ok
    assert not ask(reg, "How big is object one").ok


def test_concrete_continuation_still_checked_against_policy(reg, tmp_path):
    for n in range(52):
        (tmp_path / f"note-{n}").touch()
    request = "Find files matching note"
    assert ask(reg, request).ok
    reg.ctx.policy = Policy.from_dict({"commands": {"deny": ["--after @50"]}})
    assert ask(reg, "Show the next page of files").denied
    reg.ctx.policy = Policy.from_dict({"commands": {"confirm": ["--after @50"]}})
    assert ask(reg, request).ok
    assert ask(reg, "Show the next page of files").denied


@pytest.mark.parametrize("task", [
    "Which file is largest?", "How many files are in this folder?",
    "Show the largest listed file and send it", "Show the next page",
    "How big is the first file?", "How big is object one and two?",
    "Find file named ../secret", 'Find file named ".hidden"', 'Find file named "../other"',
    "Show the next files and delete duplicates", "How many files are listed?\nCopy a.txt to b.txt",
])
def test_ambiguous_or_compound_requests_are_not_local(task):
    assert objects.resolve_request(task) is None


def test_file_comparison_can_span_observations_and_rejects_changes(reg, tmp_path):
    (tmp_path / "a").write_bytes(b"123")
    (tmp_path / "b").write_bytes(b"1")
    assert ask(reg, "Show file named a").verified
    assert ask(reg, "Find the file called b").verified
    result = ask(reg, "Which is bigger, object number one or object two?")
    assert result.verified and result.data == {"sizes": {"@1": 3, "@2": 1}}
    assert ">" in result.text
    assert "<" in ask(reg, "Compare the sizes of object @2 and object @1").text
    assert not ask(reg, "Which is larger object one or object one?").ok
    (tmp_path / "a").write_bytes(b"2")
    assert not ask(reg, "Which is bigger object 1 or object 2").ok


def test_shorthand_review_checks_concrete_destination_before_metadata_read(reg, tmp_path):
    path = tmp_path / "restricted"
    path.mkdir()
    (path / "a").touch()
    assert ask(reg, "list files restricted").verified
    reg.ctx.policy = Policy.from_dict({"commands": {"deny": ["restricted"]}})
    assert ask(reg, "How big is object one").denied
    assert ask(reg, "Total size of listed files").denied
