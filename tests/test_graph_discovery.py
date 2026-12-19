"""Graph invariants using disposable folders and simulated Apple Events only."""
import json
import os
import shutil
from pathlib import Path

import pytest

from infinite import dsl
from infinite.agent import Agent
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets, objects, script


@pytest.fixture
def reg(tmp_path):
    registry = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    yield registry
    registry.close()


def run(reg, command):
    parsed = dsl.parse(command, reg.commands())
    assert len(parsed.actions) == 1
    return reg.execute(parsed.actions[0])


def test_filename_query_is_local_literal_and_unicode_aware(tmp_path, reg):
    for i in range(120):
        (tmp_path / f"file-{i}.csv").touch()
    name = "Re\u0301sume\u0301 2+[final].pdf"
    (tmp_path / name).write_text("cover\nsummary")
    (tmp_path / ".résumé 2+[final].pdf").touch()
    (tmp_path / "résumé 2+[final].dir").mkdir()
    (tmp_path / "résumé 2+[final].link").symlink_to(name)
    fake = Fake([])
    agent = Agent(fake, reg, state_dir=str(tmp_path / ".state"))
    reply = agent.run('Find files matching "RÉSUMÉ 2+[final]".')
    assert reply.status == "done" and '2+[final].pdf' in reply.answer
    assert ".dir" not in reply.answer and ".link" not in reply.answer
    assert reply.answer.count(".pdf") == 1
    assert agent.run("Count lines in object one", follow_up=True).answer.startswith("2 lines")
    assert not fake.calls
    assert objects.resolve_request("find files matching reports and send them") is None
    assert not run(reg, "objects files --name ../bad").ok


def test_continue_within_query_only(tmp_path, reg):
    sub = tmp_path / "my folder"
    sub.mkdir()
    for i in range(115):
        (sub / f"{i}.txt").touch()
        (sub / f"{i}.csv").touch()
    query = 'objects files "my folder" --name TXT'
    first = run(reg, query)
    assert first.data["after"] == "@50" and "--after @50" in first.text
    assert not run(reg, "objects files --name TXT --after @50").ok
    assert not run(reg, 'objects files "my folder" --name csv --after @50').ok
    assert not run(reg, query + " --after @999").ok
    second = run(reg, query + " --after @50")
    third = run(reg, query + " --after " + second.data["after"])
    items = [i["name"] for page in (first, second, third) for i in page.data["items"]]
    assert sorted(items) == sorted(f"{i}.txt" for i in range(115))
    assert not third.data["more"] and "after" not in third.data
    anchor = sub / first.data["items"][-1]["name"]
    anchor.write_text("changed")
    assert not run(reg, query + " --after @50").ok
    anchor.unlink()
    assert not run(reg, query + " --after @50").ok


def test_continuation_discovers_a_name_after_first_page(tmp_path, reg):
    for i in range(85):
        (tmp_path / f"doc-{i:03}").touch()
    listing = run(reg, "objects files")
    visible = {i["name"] for i in listing.data["items"]}
    name = next(p.name for p in tmp_path.iterdir() if p.name not in visible)
    result = run(reg, f"objects files --name {name}")
    assert [i["name"] for i in result.data["items"]] == [name]


def test_cancel_search_without_publishing_partial_page(tmp_path, reg):
    for i in range(250):
        (tmp_path / f"t{i}").touch()
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls > 3

    reg.ctx.cancelled = cancelled
    listing = run(reg, "objects files --name missing")
    assert not listing.ok and "cancelled" in listing.text
    assert not objects.graph(reg.ctx).nodes


def test_successful_read_extends_handle_lifetime(tmp_path, reg):
    (tmp_path / "a.txt").write_text("keep")
    run(reg, "objects files")
    graph = objects.graph(reg.ctx)
    for i in range(511):
        graph.observe(objects.Node("notes", "", {"id": i, "parent": "notes"}))
    assert run(reg, "object @1 lines").verified
    graph.observe(objects.Node("notes", "", {"id": 511, "parent": "notes"}))
    assert "@1" in graph.nodes and "@2" not in graph.nodes


def test_in_place_edit_refreshes_but_replacement_gets_new_handle(tmp_path, reg):
    path = tmp_path / "entry"
    path.write_text("one")
    assert run(reg, "objects files").data["items"][0]["ref"] == "@1"
    path.write_text("first\nsecond")
    assert run(reg, "objects files").data["items"][0]["ref"] == "@1"
    replacement = tmp_path / ".new"
    replacement.write_text("replacement")
    replacement.replace(path)
    assert run(reg, "objects files").data["items"][0]["ref"] == "@2"
    assert not run(reg, "object @1 lines").ok
    assert run(reg, "object @2 lines").verified


@pytest.mark.parametrize(("body", "lines"), [
    (b"", 0), (b"\r", 1), (b"a\r\nb\rc\nd", 4), (b"a\r\nb\r\n", 2), (b"\n\r\r\n\n", 4)
])
def test_line_endings_across_chunk_boundary(tmp_path, reg, monkeypatch, body, lines):
    monkeypatch.setattr(objects, "CHUNK", 2)
    (tmp_path / "lines.txt").write_bytes(body)
    result = run(reg, "lines lines.txt")
    assert result.verified and result.text.startswith(f"{lines} lines")


def test_stop_while_verifying_copy_cleans_stage(tmp_path, reg, monkeypatch):
    (tmp_path / "source").write_text("sample")
    chunks = objects._chunks

    def interrupted(ctx, stream):
        if stream.writable():
            ctx.cancelled = lambda: True
        yield from chunks(ctx, stream)

    monkeypatch.setattr(objects, "_chunks", interrupted)
    result = run(reg, "copy source copy.txt")
    assert not result.ok and "cancelled" in result.text
    assert list(tmp_path.iterdir()) == [tmp_path / "source"]


def test_directory_swap_during_copy_never_publishes_to_replacement(tmp_path, reg, monkeypatch):
    (tmp_path / "source").write_text("original")
    dest = tmp_path / "dest"
    dest.mkdir()
    moved = tmp_path / "original-dest"
    chunks = objects._chunks

    def move(ctx, stream):
        if stream.writable():
            dest.rename(moved)
            dest.mkdir()
        yield from chunks(ctx, stream)

    monkeypatch.setattr(objects, "_chunks", move)
    result = run(reg, "copy source dest/out")
    assert not result.ok and "destination changed" in result.text
    assert not list(dest.iterdir()) and not list(moved.iterdir())


def test_destination_changed_at_publication_is_uncertain(tmp_path, reg, monkeypatch):
    (tmp_path / "source").write_text("original")
    dest = tmp_path / "dest"
    real_link = os.link

    def move(*args, **kwargs):
        real_link(*args, **kwargs)
        dest.rename(tmp_path / "moved")
        dest.mkdir()

    monkeypatch.setattr(objects.os, "link", move)
    result = run(reg, "copy source dest/out")
    assert result.uncertain and not result.verified
    assert not list(dest.iterdir()) and (tmp_path / "moved/out").read_text() == "original"


def test_names_cannot_add_lines_to_approval(tmp_path, reg):
    (tmp_path / "line\nbreak").touch()
    run(reg, "objects files")
    seen = []
    reg.ctx.confirm = True
    reg.ctx.review = lambda text, _: seen.append(text) or False
    assert run(reg, "object @1 copy out.txt").denied
    assert len(seen[0].splitlines()) == 3 and r"line\nbreak" in seen[0]


def test_read_note_uses_one_guarded_adapter_call(reg, monkeypatch):
    calls = []
    row = dict(id="a", parent="b", version=4, name="Test")

    def adapter(kind, query, target=None, verb=None, value=None):
        calls.append(verb)
        if verb == "read":
            assert target == row
            return [dict(text="note body")]
        return [row]

    monkeypatch.setattr(objects, "app_rows", adapter)
    run(reg, "objects notes Test")
    assert run(reg, "object @1 read").text == "note body"
    assert calls == [None, "read"]


@pytest.mark.skipif(not shutil.which("osascript"), reason="macOS only")
def test_protected_notes_and_read_race_with_jxa_fixture():
    adapter = Path(objects.__file__).with_name("objects.js").read_text()
    assert "Application(appName)" in adapter
    fixture = """
    let version = 1
    const note = {id: () => "target", name: () => "public", passwordProtected: () => false,
        container: () => ({id: () => "folder"}), modificationDate: () => new Date(version),
        plaintext: () => {version++; return "changed content"}}
    function mockApp() {
        const notes = () => Array(55).fill({passwordProtected: () => true}).concat([note])
        notes.whose = () => () => [note]
        return {notes}
    }
    const rows = objects("Notes", "notes", "", null, null, null)
    let changed = false
    try { objects("Notes", "notes", "", rows[0], "read", null) }
    catch (e) { changed = String(e).indexOf("changed during read") !== -1 }
    JSON.stringify({rows, changed})
    """
    ok, raw = script.run_osa(adapter.replace("Application(appName)", "mockApp(appName)") + fixture, "JavaScript")
    assert ok, raw
    result = json.loads(raw)
    assert [r["name"] for r in result["rows"]] == ["public"]
    assert result["changed"]


def test_continuation_rejects_changed_directory(tmp_path, reg):
    for i in range(51):
        (tmp_path / f"doc-{i}").touch()
    first = run(reg, "objects files")
    (tmp_path / "new").touch()
    resumed = run(reg, "objects files --after " + first.data["after"])
    assert not resumed.ok and "folder changed" in resumed.text


def test_swapped_stage_is_not_published_or_removed(tmp_path, reg, monkeypatch):
    (tmp_path / "source").write_text("original")
    chunks = objects._chunks
    swapped = []

    def replace(ctx, stream):
        if stream.writable():
            path = next(tmp_path.glob(".infinite-*"))
            path.rename(tmp_path / "moved")
            path.write_text("other process")
            swapped.append(path)
        yield from chunks(ctx, stream)

    monkeypatch.setattr(objects, "_chunks", replace)
    result = run(reg, "copy source out.txt")
    assert not result.ok and not (tmp_path / "out.txt").exists()
    assert swapped[0].read_text() == "other process"


def test_review_displays_resolved_destination_and_rejects_redirect(tmp_path, reg):
    source = tmp_path / "source"
    source.write_text("original")
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    link = tmp_path / "via"
    link.symlink_to("one")
    seen = []

    def approve(text, reason):
        seen.append(text)
        link.unlink()
        link.symlink_to("two")
        return True

    reg.ctx.confirm = True
    reg.ctx.review = approve
    result = run(reg, "copy source via/out.txt")
    assert str(tmp_path / "one/out.txt") in seen[0]
    assert not result.ok and not (tmp_path / "one/out.txt").exists()
    assert not (tmp_path / "two/out.txt").exists()
