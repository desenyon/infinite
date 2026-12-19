"""Generalized trajectories: literals the task shares with its steps become typed params."""
from infinite.agent import Agent
from infinite.macros import MacroStore, induce, template_regex
from infinite.providers.fake import Fake
from infinite.tools import Context, Registry, default_toolsets


def test_induce_and_match_variants():
    t, steps, kinds = induce("copy the 3 newest files from ~/Downloads to ~/Archive",
                             ["$ ls -t ~/Downloads | head -3 > /tmp/x  # since 2025",
                              "$ mkdir -p ~/Archive && cp ~/Downloads/a ~/Archive/"])
    assert t == "copy the {number1} newest files from {path1} to {path2}"
    assert steps[0] == "$ ls -t {path1} | head -{number1} > /tmp/x  # since 2025"  # whole tokens only
    assert kinds == {"number1": "number", "path1": "path", "path2": "path"}
    r = template_regex(t, kinds)
    assert r.fullmatch("Copy the 10 newest files from ~/Desktop to ~/Old.").groupdict() == \
        {"number1": "10", "path1": "~/Desktop", "path2": "~/Old"}


def test_values_cannot_inject():
    t, _, kinds = induce('note titled "Groceries" in ~/notes', ['$ echo "Groceries" > ~/notes/x'])
    r = template_regex(t, kinds)
    assert r.fullmatch('note titled "Ideas" in ~/notes')
    assert not r.fullmatch('note titled "x$(rm -rf ~)" in ~/notes')
    assert not r.fullmatch('note titled "Ideas" in ~/notes; rm -rf ~')


def test_task_only_literals_stay_text():
    t, steps, kinds = induce("archive logs older than 30 days", ["$ find . -name '*.log' -mtime +7 -delete"])
    assert kinds == {} and t == "archive logs older than 30 days"


def test_term_keys_are_not_params(tmp_path):
    store = MacroStore(str(tmp_path))
    m = store.save("m", "t", ['term send py "1{enter}"', "$ echo {who}"])
    assert m.params == ["who"]
    assert m.render({"who": "x"}) == ['term send py "1{enter}"', "$ echo x"]


def test_variant_copies_with_zero_model_calls(tmp_path):
    (tmp_path / "src").mkdir()
    for i in range(4):
        (tmp_path / "src" / f"f{i}.txt").write_text(str(i))
    state = tmp_path / ".inf"

    def agent(script):
        reg = Registry(default_toolsets(), Context(allow_code=True, cwd=str(tmp_path)))
        prov = Fake(script)
        return Agent(prov, reg, macros=MacroStore(str(state / "macros")), state_dir=str(state)), prov

    a, prov = agent(["$ mkdir -p ./out_a && cp ./src/f1.txt ./out_a/", "done copied"])
    res = a.run("copy ./src/f1.txt into ./out_a")
    assert res.status == "done" and len(prov.calls) == 2
    assert MacroStore(str(state / "macros")).all() == []
    (tmp_path / "out_b").mkdir()

    b, prov2 = agent(["done should not be called"])
    res2 = b.run("Copy ./src/f3.txt to ./out_b")
    assert res2.model == "native" and prov2.calls == [] and res2.usage.prompt == 0
    assert (tmp_path / "out_b" / "f3.txt").read_text() == "3"


def test_index_keeps_working_across_process_updates(tmp_path, monkeypatch):
    from infinite.macros import MacroStore
    a, b = MacroStore(str(tmp_path)), MacroStore(str(tmp_path))
    b.save("first", "one", ["ls"])
    assert a.match("one")
    with monkeypatch.context() as m:
        m.setattr(a, "all", lambda: (_ for _ in ()).throw(AssertionError("rescanned")))
        assert not a.match("unrelated")
    b.save("first", "two", ["ls"])
    assert a.match("two") and not a.match("one")
