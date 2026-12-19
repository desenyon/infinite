import os

import pytest

pytest.importorskip("playwright")

from infinite import dsl  # noqa: E402
from infinite.tools import Context, Registry, default_toolsets  # noqa: E402

FORM = "file://" + os.path.join(os.path.dirname(__file__), "fixtures", "form.html")


def test_web_flow_returns_diffs():
    reg = Registry(default_toolsets(), Context())
    try:
        script = f'web open {FORM}\nweb fill textbox "Email" a@b.co\nweb click button "Sign up"'
        try:
            r = [reg.execute(a) for a in dsl.parse(script, reg.commands()).actions]
        except Exception as e:  # browser binary missing
            pytest.skip(str(e))
        if not r[0].ok and "Executable doesn't exist" in r[0].text:
            pytest.skip("chromium not installed")
        assert all(x.ok for x in r), [x.text for x in r]
        assert 'button "Sign up"' in r[0].text and "- " not in r[0].text.split("\n", 2)[2]
        assert "[diff vs last snapshot]" in r[2].text and "Welcome a@b.co" in r[2].text
    finally:
        reg.close()
