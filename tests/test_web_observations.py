"""No external URLs, real accounts, displays, or user browser connections."""
from unittest.mock import Mock

import pytest

pytest.importorskip("playwright")
from infinite import dsl, tokens
from infinite.tools import Context, Registry, default_toolsets, web


@pytest.fixture
def tab(monkeypatch):
    monkeypatch.delenv("INFINITE_CDP", raising=False)
    monkeypatch.setenv("INFINITE_HEADLESS", "1")
    reg = Registry(default_toolsets(), Context())
    reg.loaded.add("web")
    try:
        try:
            page = web._b(reg.ctx).page
        except Exception as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("chromium not installed")
            raise
        page.route("**/*", lambda route: route.abort())
        yield reg, page
    finally:
        reg.close()


def run(reg, command):
    [action] = dsl.parse(command, reg.commands()).actions
    return reg.execute(action)


def test_aria_password_values_never_enter_cache(tab):
    reg, page = tab
    page.set_content("""
      <label>Password: <input type=password value="synthetic-a"></label>
      <input type=password aria-label="Login: field" value="synthetic-b" required>
      <input type=password role=searchbox value="synthetic-c">
      <input type=password aria-label='Name "A"' value="synthetic-d">
      <button>Continue</button>""")
    result = run(reg, "web snap")
    assert result.ok and 'button "Continue"' in result.text and 'textbox "Password:"' in result.text
    assert "synthetic" not in result.text and "synthetic" not in repr(reg.ctx.state["web"].last)
    assert "inline values hidden" in result.text


def test_main_article_and_body(tab):
    reg, page = tab
    for markup, expected in (
        ("<main hidden>Stale</main><article>Current</article>", "Current"),
        ("<article>Aside</article><main>Main</main>", "Main"),
        ("<p>Side</p><div role=main>Primary</div>", "Primary"),
        ("<p>Fallback</p>", "Fallback"),
    ):
        page.set_content(markup)
        assert run(reg, "web text").text == expected
    assert run(reg, "web text p").text == "Fallback"


def test_snapshot_route_identity_and_scope(tab):
    reg, page = tab
    page.set_content('<main><h1>Heading</h1><p>Contents of page</p><button>Save</button></main>')
    baseline = run(reg, "web snap")
    assert baseline.stale_key
    repeat = run(reg, "web snap")
    assert "(no change)" in repeat.text and repeat.stale_key is None
    page.evaluate("location.hash = 'route-2'")
    changed = run(reg, "web snap")
    assert "Heading" in changed.text and "[diff" not in changed.text
    scope = run(reg, "web snap --full button")
    assert "Heading" not in scope.text and "Save" in scope.text and scope.stale_key is None
    assert "Heading" in run(reg, "web snap").text
    assert "Heading" in run(reg, "web snap --full").text


def test_large_repeated_list_uses_bounded_delta(tab, monkeypatch):
    reg, page = tab
    page.set_content('<ol>' + '<li>Count</li>' * 2000 + '</ol><button>Accept</button>')
    assert run(reg, "web snap").ok
    monkeypatch.setattr(web.diff, "outline_diff", Mock(side_effect=AssertionError("quadratic fallback")))
    page.get_by_role("button").evaluate("e => e.innerText = 'Cancel'")
    result = run(reg, "web snap")
    assert '- button "Accept"' in result.text and '+ button "Cancel"' in result.text
    assert tokens.count(result.text) < 30 and result.raw_tokens > 1000
    assert result.stale_key is None


def test_bounded_snapshot_and_delta(tab):
    reg, page = tab
    reg.ctx.result_budget = 150
    page.set_content("".join(f"<p>Entry {i}</p>" for i in range(400)))
    first = run(reg, "web snap")
    assert first.raw_tokens > 150 and tokens.count(first.text) <= 150
    page.set_content("".join(f"<p>{'Changed' if i < 100 else 'Entry'} {i}</p>" for i in range(400)))
    assert tokens.count(run(reg, "web snap").text) <= 150
    page.set_content("<p>" + "x" * (web.MAX_BASELINE + 1) + "</p>")
    assert run(reg, "web snap").ok
    assert reg.ctx.state["web"].last is None


def test_contenteditable_fill_and_rejected_update(tab):
    reg, page = tab
    page.set_content('<div contenteditable="true" role=textbox aria-label=Editor></div>'
                     '<input aria-label=Locked oninput="this.value=0">')
    assert run(reg, 'web fill textbox Editor "one two"').verified
    assert page.locator("div").inner_text() == "one two"
    rejected = run(reg, "web fill textbox Locked 17")
    assert not rejected.ok and rejected.uncertain


def test_wait_cancels_between_poll_slices(tab):
    reg, page = tab
    page.set_content("<button>Found</button>")
    assert run(reg, "web wait button Found").ok
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    called = []

    def missing(**kwargs):
        called.append(kwargs["timeout"])
        reg.ctx.cancelled = lambda: True
        raise PlaywrightTimeout("not ready")

    target = Mock()
    target.wait_for.side_effect = missing
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(web, "locate", lambda *_: target)
        result = run(reg, "web wait button Absent")
    assert not result.ok and result.text == "cancelled" and called == [250]


def test_bad_targets_rejected_before_startup(monkeypatch):
    def invalid():
        raise AssertionError("launched a browser")

    monkeypatch.setattr(web, "Browser", invalid)
    reg = Registry(default_toolsets(), Context())
    reg.loaded.add("web")
    for command in ("web fill label one", "web open here there", "web click css",
                    "web wait button one two", "web press Enter again", "web back extra",
                    "web snap a b", "web text a b"):
        result = run(reg, command)
        assert not result.ok and "usage:" in result.text and not result.uncertain


def test_cancel_during_launch_never_dispatches(monkeypatch):
    ctx = Context()
    page = Mock()

    def launch():
        ctx.cancelled = lambda: True
        return Mock(page=page)

    monkeypatch.setattr(web, "Browser", launch)
    with pytest.raises(web.UsageError, match="cancelled"):
        web._click(dsl.Action("click", ["button", "Submit"]), ctx)
    assert not page.mock_calls


def test_failed_start_and_attached_close(monkeypatch):
    from playwright import sync_api
    driver = Mock()
    monkeypatch.setattr(sync_api, "sync_playwright", lambda: Mock(start=lambda: driver))
    monkeypatch.delenv("INFINITE_CDP", raising=False)
    driver.chromium.launch.side_effect = RuntimeError("launch failed")
    with pytest.raises(RuntimeError, match="launch failed"):
        web.Browser()
    driver.stop.assert_called_once()
    driver.reset_mock()
    monkeypatch.setenv("INFINITE_CDP", "mock-only")
    browser = Mock(contexts=[Mock(pages=[Mock()])])
    driver.chromium.connect_over_cdp.return_value = browser
    connection = web.Browser()
    connection.close()
    connection.close()
    browser.close.assert_not_called()
    driver.stop.assert_called_once()


def test_navigation_mid_snapshot_invalidates_observation():
    page = Mock(url="https://fixture.invalid/one")
    page.locator.return_value.first.aria_snapshot.return_value = "- button Save"
    page.locator.return_value.count.return_value = 0

    def changed():
        page.url = "https://fixture.invalid/two"
        return "Destination"

    page.title.side_effect = changed
    browser = Mock(page=page, last=("old", "body", "prior"))
    with pytest.raises(RuntimeError, match="page changed"):
        web._snap(Context(state={"web": browser}))
    assert browser.last is None


def test_no_browser_launch_without_review_or_desktop(monkeypatch):
    create = Mock()
    monkeypatch.setattr(web, "Browser", create)
    reg = Registry(default_toolsets(), Context(confirm=True, review=lambda *_: False))
    reg.loaded.add("web")
    assert run(reg, "web click button Submit").denied
    assert run(reg, "web eval 1").denied
    monkeypatch.setenv("INFINITE_HEADLESS", "0")
    reg.ctx.wait_for_desktop = lambda _: False
    assert run(reg, "web snap").denied
    create.assert_not_called()
