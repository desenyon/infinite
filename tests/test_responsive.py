from infinite import dsl, tokens, compress
from infinite.tools import Registry, Context, default_toolsets


def test_chunked_actions():
    s = '# note\nwrite x <<T\n$ no\nT\n```sh\necho yes\n```\nread x\n'
    parser = dsl.StreamParser({"write", "read"})
    assert [a for c in s for a in parser.feed(c)] == dsl.parse(s, {"write", "read"}).actions


def test_long_lines_and_significant_status(tmp_path):
    (tmp_path / "log").write_text("a" * 100000 + "\nlast")
    reg = Registry(default_toolsets(), Context(cwd=str(tmp_path)))
    first, second = [reg.execute(a) for a in dsl.parse("read log\nread log 2:", reg.commands()).actions]
    assert tokens.count(first.text) <= reg.ctx.result_budget and "truncated" in first.text
    assert "2|last" in second.text
    assert "503" in compress.compress("status 200\nstatus 503\nstatus 200")


def test_browser_continuation(tmp_path):
    import pytest
    pytest.importorskip("playwright")
    from bench.audit import web_follow_up
    results = web_follow_up(tmp_path)
    if results and "Executable doesn't exist" in str(results):
        pytest.skip("missing chromium")
    assert len(results) == 2 and all(r["ok"] and r["signup"] for r in results), results
