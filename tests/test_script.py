"""App scripting toolset: dictionary outlines, osascript, policy."""
import os
import shutil
import sys

import pytest

from infinite import dsl
from infinite.tools import Context, Registry, default_toolsets, script

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "sdef")
mac = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("osascript"), reason="macOS only")


def fixture(tmp_path):
    for f in os.listdir(FIX):
        text = open(os.path.join(FIX, f)).read().replace("__DIR__", str(tmp_path).lstrip("/"))
        (tmp_path / f).write_text(text)
    return str(tmp_path / "Todo.sdef")


def test_outline_resolves_includes_and_compacts(tmp_path):
    script.outline.cache_clear()
    text = script.outline(fixture(tmp_path))
    assert text.splitlines()[0] == "[Standard Suite] open, make"  # standard suite: one line
    assert "cmd complete task at:date? → boolean" in text
    assert "secret" not in text  # hidden
    assert "class task has tag | name:text, id°:text, due:date|missing_value" in text
    assert "enum priority: low / high" in text
    full = script.outline(fixture(tmp_path), True)
    assert "cmd make new:type → specifier" in full


def run(reg, line):
    return reg.execute(dsl.parse(line, reg.commands()).actions[0])


@mac
def test_osa_and_jxa_return_values():
    reg = Registry(default_toolsets(), Context(allow_code=True))
    r = run(reg, "osa <<E\nreturn 6 * 7\nE")
    assert r.ok and r.text.endswith("42")  # first use also loads the toolset docs
    r = run(reg, "jxa <<E\n[1,2,3].map(x => x * 2).join(',')\nE")
    assert r.ok and r.text.strip() == "2,4,6"
    r = run(reg, "osa <<E\nerror \"nope\" number -128\nE")
    assert not r.ok and "nope" in r.text


@mac
def test_osa_shell_escape_obeys_risky_policy():
    reg = Registry(default_toolsets(), Context(allow_code=True))
    reg.loaded.add("app")
    r = run(reg, 'osa <<E\ndo shell script "sudo rm -rf /"\nE')
    assert not r.ok and "denied" in r.text


@mac
def test_real_dictionary_is_small():
    from infinite import tokens

    app = script.app_path("Notes")
    if not app or not script.sdef_path(app):
        pytest.skip("Notes not present")
    text = script.outline(script.sdef_path(app))
    assert "class note" in text and tokens.count(text) < 600


@mac
def test_clipboard_roundtrip():
    reg = Registry(default_toolsets(), Context(allow_code=True))
    reg.loaded.add("app")
    import subprocess

    before = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    try:
        assert run(reg, "clip set <<E\ninfinite-clip-test\nE").ok
        assert "infinite-clip-test" in run(reg, "clip").text
    finally:
        subprocess.run(["pbcopy"], input=before, text=True)
