from unittest.mock import Mock

import pytest

from infinite import dsl, mcp
from infinite.agent import Agent
from infinite.macros import Macro
from infinite.policy import Policy
from infinite.tools import Context, Registry, default_toolsets, screen, ax_macos


def run(reg, command):
    return reg.execute(dsl.parse(command, reg.commands()).actions[0])


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path), approve=lambda _: True))
    reg.loaded.update({"ax", "screen"})
    click = Mock()
    monkeypatch.setattr(screen, "click", click)
    monkeypatch.setattr(screen, "unobstructed", lambda *_: True)
    yield reg, click
    reg.close()


def test_cursor_is_not_a_first_action(desktop):
    reg, click = desktop
    assert not run(reg, "screen click 10 20").ok
    assert mcp.call(reg, "screen click 10 20")["isError"]
    assert not Agent(None, reg).replay(Macro("a", "t", ["screen click 10 20"]))[0]
    click.assert_not_called()


def test_last_resort_bound_to_window_and_one_approval(desktop, monkeypatch):
    reg, click = desktop
    approvals = []
    reg.ctx.review = lambda cmd, reason: approvals.append(reason) or True
    win = ("Canvas", 123, 42, (100, 200, 300, 400))
    monkeypatch.setattr(screen, "front_window", lambda: win)
    monkeypatch.setattr(screen, "inspect_target", lambda ctx, name, label: None)
    monkeypatch.setattr(screen, "ocr_region", lambda ctx, region: screen.Result("120,210 star"))
    assert run(reg, 'screen fallback "star"').ok
    assert run(reg, "screen click 120 210").ok
    assert approvals == ["pointer"]
    click.assert_called_once_with(120, 210, "left", 1)
    assert not run(reg, "screen click 120 210").ok
    assert run(reg, 'screen fallback "star"').ok
    assert not run(reg, "screen click 20 10").ok
    assert run(reg, 'screen fallback "star"').ok
    win = ("Canvas", 123, 55, (100, 200, 300, 400))
    assert not run(reg, "screen click 120 210").ok
    assert click.call_count == 1


def test_exposed_control_never_unlocks_pointer(desktop, monkeypatch):
    reg, click = desktop
    monkeypatch.setattr(screen, "front_window", lambda: ("Canvas", 123, 42, (0, 0, 300, 400)))
    monkeypatch.setattr(screen, "inspect_target", lambda *a: "#2 button Save")
    reg.ctx.review = lambda *a: True
    assert not run(reg, 'screen fallback "Save"').ok
    assert not run(reg, "screen click 120 210").ok
    click.assert_not_called()


def test_blocked_focus_never_types(desktop, monkeypatch):
    reg, _ = desktop
    reg.ctx.policy = Policy.from_dict({"apps": {"deny": ["Mail"]}})
    app = Mock()
    app.localizedName.return_value = "Mail"
    monkeypatch.setattr(ax_macos, "_find_app", lambda name: app)
    send = Mock()
    monkeypatch.setattr(ax_macos, "_osa", send)
    assert not run(reg, "ax type text").ok
    assert not run(reg, "ax key return").ok
    send.assert_not_called()


def test_partial_and_policy_denied_write(desktop, tmp_path):
    reg, _ = desktop
    assert mcp.call(reg, "write test <<E\noops")["isError"]
    reg.ctx.policy = Policy.from_dict({"commands": {"deny": ["write test"]}})
    assert not run(reg, "write test <<E\noops\nE").ok
    assert not (tmp_path / "test").exists()


def test_pointer_needs_unique_still_visible_text(desktop, monkeypatch):
    reg, click = desktop
    reg.ctx.review = lambda *_: True
    monkeypatch.setattr(screen, "front_window", lambda: ("Canvas", 123, 42, (0, 0, 300, 400)))
    monkeypatch.setattr(screen, "inspect_target", lambda *_: None)
    observation = "20,30 Save"
    monkeypatch.setattr(screen, "ocr_region", lambda *_: screen.Result(observation))
    monkeypatch.setattr(screen, "unobstructed", lambda *_: True, raising=False)
    assert run(reg, "screen fallback Save").ok
    assert not run(reg, "screen click 270 310").ok
    assert run(reg, "screen fallback Save").ok
    observation = "20,30 Delete"
    assert not run(reg, "screen click 20 30").ok
    observation = "20,30 Save\n90,70 Save"
    assert not run(reg, "screen fallback Save").ok
    click.assert_not_called()
