from infinite import dsl
from infinite.agent import Agent
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets
from infinite.macros import MacroStore


def run(reg, command):
    parsed = dsl.parse(command, reg.commands())
    assert parsed.actions, command
    return reg.execute(parsed.actions[0])


def test_live_files_have_scoped_capabilities_and_versions(tmp_path):
    path = tmp_path / "alpha file"
    path.write_text("one\ntwo\n")
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    obs = run(reg, "objects files .")
    assert "@1" in obs.text and "copy" in obs.text
    assert run(reg, "object @1 lines").text.startswith("2 lines")
    path.write_text("changed")
    assert not run(reg, "object @1 copy b").ok
    assert not (tmp_path / "b").exists()
    run(reg, "objects files .")
    assert run(reg, "object @1 copy b").verified
    assert (tmp_path / "b").read_text() == "changed"
    assert not run(reg, "object @1 copy b").ok


def test_source_change_no_raw_auto_replay(tmp_path):
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    store = MacroStore(str(tmp_path / "macros"))
    store.save("danger", "current color", ["write summary <<E\nblue\nE"])
    agent = Agent(Fake(["done green"]), reg, macros=store, state_dir=str(tmp_path))
    assert agent.run("current color").answer == "green"
    assert not (tmp_path / "summary").exists()


def test_native_repeat_has_fresh_answer_with_no_inference(tmp_path):
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    f = Fake(["done stale"])
    a = Agent(f, reg, state_dir=str(tmp_path))
    for n in (2, 4):
        (tmp_path / "log.txt").write_text("abc\n" * n)
        r = a.run("count lines in log.txt")
        assert r.status == "done" and r.answer.startswith(str(n) + " lines")
    assert not f.calls


def test_reminders_recheck_identity_and_effect(tmp_path, monkeypatch):
    from infinite.tools import objects
    rows = [dict(id="abc", name="Read", parent="list", version=1, completed=False)]
    def backend(kind, query, target=None, verb=None, value=None):
        if verb:
            rows[0]["completed"] = True
        return [dict(row) for row in rows]
    monkeypatch.setattr(objects, "app_rows", backend)
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path), review=lambda *_: True))
    assert "Read" in run(reg, "objects reminders Read").text
    rows.append(dict(rows[0]))
    assert not run(reg, "object @1 complete").ok
    assert not rows[0]["completed"]
    rows.pop()
    assert run(reg, "object @1 complete").verified and rows[0]["completed"]


def test_native_cli_requires_no_credentials(tmp_path):
    import subprocess
    import sys
    (tmp_path / "a.txt").write_text("hello")
    result = subprocess.run([sys.executable, "-m", "infinite.cli", "run", "count lines in a.txt"],
                            cwd=tmp_path, capture_output=True, text=True, env={"HOME": str(tmp_path)})
    assert result.returncode == 0 and "1 lines" in result.stdout


def test_jxa_adapter_without_live_apps():
    import shutil
    import pytest
    from pathlib import Path
    from infinite.tools import script, objects
    if not shutil.which("osascript"):
        pytest.skip("macOS only")
    src = Path(objects.__file__).with_name("objects.js").read_text()
    fixture = """
    function mockApp() {
        return { reminders: () => [{id: () => 'a', name: () => 'Read', container: () => ({id: () => 'list'}),
            modificationDate: () => new Date(0), completed: () => false}] }
    }
    JSON.stringify(objects('Reminders', 'reminders', '', null, null, null))
    """
    ok, text = script.run_osa(src.replace("Application(appName)", "mockApp(appName)") + fixture, "JavaScript")
    assert ok and '"name":"Read"' in text, text


def test_bounded_discovery_and_recent_handles(tmp_path):
    from infinite.tools.objects import Graph, Node
    for i in range(60):
        (tmp_path / f"a{i}").touch()
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    obs = run(reg, "objects files")
    assert len(obs.data["items"]) == 50 and obs.data["more"]
    assert obs.text.count("[lines, copy]") == 1
    assert all(i["verbs"] == ["lines", "copy"] for i in obs.data["items"])
    graph = Graph()
    def add(i):
        return graph.observe(Node("files", "", {"parent": "dir", "id": str(i)}))
    for i in range(512):
        add(i)
    assert add(0) == "@1" and add(512) == "@513"
    assert "@1" in graph.nodes and "@2" not in graph.nodes
    assert add(1) == "@514"


def test_spoken_listing_keeps_paths_exact(tmp_path):
    from infinite.tools.objects import resolve_request

    (tmp_path / "Case.txt").write_text("one\ntwo")
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    try:
        for phrase in ("List files.", "list files", "LIST FILES?"):
            action = resolve_request(phrase)
            result = reg.execute(action)
            assert result.verified and result.data["items"][0]["name"] == "Case.txt"
            assert run(reg, "object @1 lines").text.startswith("2 lines")
        assert resolve_request('list files "FoLDer."').args == ["files", "FoLDer."]
        assert resolve_request("list files.\ncopy a to b") is None
    finally:
        reg.close()


def test_spoken_handles_are_scoped_read_only_and_verbatim(tmp_path):
    from infinite.tools.objects import resolve_request

    (tmp_path / 'a"b.txt').write_text("first\nsecond")
    fake = Fake([])
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    agent = Agent(fake, reg, state_dir=str(tmp_path))
    listing = agent.run("Show me the files in this folder.")
    assert '@1 "a\\"b.txt"' in listing.answer
    for phrase in ("How many lines are in object number one?", "Count lines in object @1."):
        assert agent.run(phrase, follow_up=True).answer.startswith("2 lines")
    assert agent.run("Count lines in object 1").status == "error"
    assert not fake.calls
    for phrase in ("Count lines in the first file", "Delete object one", "List files and send them",
                   "Count lines in object 1 and 2", "Show files.\nCopy foo to bar"):
        assert resolve_request(phrase) is None


def test_graph_checks_the_open_descriptor(tmp_path, monkeypatch):
    import os
    from infinite.tools import objects

    path = tmp_path / "source"
    path.write_text("original")
    other = tmp_path / ".other"
    other.write_text("wrong\nfile")
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    run(reg, "objects files")
    real_open = os.open

    def replaced(name, flags, *args, **kwargs):
        return real_open(other if name == path else name, flags, *args, **kwargs)

    monkeypatch.setattr(objects.os, "open", replaced)
    assert not run(reg, "object @1 lines").ok
    assert not run(reg, "object @1 copy out.txt").ok
    assert not (tmp_path / "out.txt").exists()
