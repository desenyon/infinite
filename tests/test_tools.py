import os

import pytest

from infinite import dsl
from infinite.tools import Context, Registry, default_toolsets


@pytest.fixture
def reg(tmp_path):
    r = Registry(default_toolsets(), Context(allow_code=True, cwd=str(tmp_path)))
    yield r
    r.close()


def run(reg, text):
    return [reg.execute(a) for a in dsl.parse(text, reg.commands()).actions]


def test_shell_state_persists(reg, tmp_path):
    os.mkdir(tmp_path / "sub")
    r = run(reg, "$ cd sub && export FOO=bar\n$ pwd; echo $FOO")
    assert r[1].text.splitlines() == [str((tmp_path / "sub").resolve()), "bar"] or r[1].text.endswith("bar")
    assert reg.ctx.cwd.endswith("sub")


def test_shell_exit_code_and_stdin(reg):
    (r,) = run(reg, "$ cat; exit_code=3; (exit $exit_code)")
    assert not r.ok and "[exit 3]" in r.text


def test_shell_syntax_error_does_not_hang(reg):
    (r,) = run(reg, "$ echo 'unterminated")
    assert not r.ok


def test_shell_timeout_restarts(reg):
    (r,) = run(reg, "$ timeout=1 sleep 5")
    assert not r.ok and "timed out" in r.text
    (r2,) = run(reg, "$ echo alive")
    assert r2.text == "alive"


def test_shell_guard_denies_risky(reg):
    (r,) = run(reg, "$ sudo rm -rf /")
    assert not r.ok and r.text.startswith("denied")


def test_fs_write_read_edit(reg, tmp_path):
    r = run(reg, """write pkg/m.py <<E
def f():
    return 1

def g():
    return 1
E
edit pkg/m.py <<E
 def g():
-    return 1
+    return 2
E
read pkg/m.py 4:5""")
    assert all(x.ok for x in r), [x.text for x in r]
    assert r[2].text.startswith("4|def g():\n5|    return 2")
    assert (tmp_path / "pkg/m.py").read_text().count("return 1") == 1


def test_edit_ambiguous_fails(reg, tmp_path):
    (tmp_path / "a.txt").write_text("x\nx\n")
    (r,) = run(reg, "edit a.txt <<E\n-x\n+y\nE")
    assert not r.ok and "2×" in r.text


def test_read_window_and_pagination(reg, tmp_path):
    reg.ctx.result_budget = 60
    (tmp_path / "big.txt").write_text("\n".join(f"row {i}" for i in range(1, 500)))
    (r,) = run(reg, "read big.txt")
    assert "next: read big.txt" in r.text and r.observe


def test_grep_and_ls(reg, tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.js").write_text("needle")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 'needle'\n")
    g, l = run(reg, "grep needle\nls")
    assert "src/a.py" in g.text and "node_modules" not in g.text
    assert "src/" in l.text and "node_modules" not in l.text


def test_lazy_toolset_autoload(reg):
    assert "ax" not in reg.loaded
    docs = reg.prompt_docs()
    assert "use NAME" in docs and "ax press" not in docs


def test_unknown_command(reg):
    from infinite.dsl import Action

    r = reg.execute(Action("nope", raw="nope"))
    assert not r.ok
