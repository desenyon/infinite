"""Live terminals: PTY + VT emulation, keys, diffs, ^C, exit, policy."""
import shlex
import sys

import pytest

from infinite import dsl
from infinite.tools import Context, Registry, default_toolsets, term

pytest.importorskip("pyte")
PY = shlex.quote(sys.executable)


@pytest.fixture
def reg(tmp_path):
    r = Registry(default_toolsets(), Context(allow_code=True, cwd=str(tmp_path)))
    r.loaded.add("term")
    yield r
    r.close()


def run(reg, line):
    return reg.execute(dsl.parse(line, reg.commands()).actions[0])


def test_encode_keys():
    assert term.encode("ls{enter}") == "ls\r"
    assert term.encode("{ctrl-c}{up}{esc}") == "\x03\x1b[A\x1b"
    assert term.encode("{nope} x") == "{nope} x"


def test_repl_roundtrip_diff_and_interrupt(reg):
    r = run(reg, f"term open py {PY} -q -i --until '>>>'")
    assert r.ok and ">>>" in r.text and "cursor" in r.text
    r = run(reg, 'term send py "x = 6 * 7{enter}"')
    assert r.ok
    r = run(reg, "term send py <<E\nprint(x)\nE")
    assert "screen diff" in r.text and "+ 42" in r.text  # only what changed
    r = run(reg, 'term send py "import time; time.sleep(30){enter}" --wait 0.3')
    r = run(reg, 'term send py "{ctrl-c}" --until KeyboardInterrupt')
    assert "KeyboardInterrupt" in r.text  # the PTY is the controlling terminal
    r = run(reg, "term read py")
    assert "(no change)" in r.text and r.observe
    r = run(reg, 'term send py "exit(){enter}" --wait 0.3')
    assert "exited 0" in r.text
    r = run(reg, 'term send py "1{enter}"')
    assert not r.ok and "exited" in r.text


def test_risky_input_is_guarded(reg):
    assert not run(reg, "term open s sudo -s").ok
    run(reg, "term open sh bash --noprofile --norc")
    r = run(reg, 'term send sh "sudo rm -rf /{enter}"')
    assert not r.ok and "denied" in r.text
    assert "sh  running" in run(reg, "term ls").text
    assert run(reg, "term close sh").ok and "(no terminals)" in run(reg, "term ls").text
