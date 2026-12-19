import json

from infinite import compress, diff, dsl, tokens

CMDS = {"read", "edit", "write", "grep", "ls", "ax", "web", "use", "sh"}


def test_strip_ansi_and_cr():
    s = "\x1b[31merror\x1b[0m: x\r\n10%\r50%\r100%\n"
    out = compress.resolve_cr(compress.strip_ansi(s))
    assert "\x1b" not in out
    assert out.splitlines()[1] == "100%"


def test_collapse_runs_identical_and_similar():
    lines = ["warn: x"] * 5 + [f"Downloading {i}/100" for i in range(100)] + ["ok"]
    out = compress.collapse_runs(lines)
    assert out[0] == "warn: x  [×5]"
    assert "  … 98 similar lines …" in out
    assert out[-1] == "ok"


def test_head_tail_keeps_salient_middle_lines():
    lines = [f"line {i} lorem ipsum dolor" for i in range(2000)]
    lines[1000] = "Traceback (most recent call last): boom"
    out = compress.compress("\n".join(lines), budget=300)
    assert "Traceback" in out
    assert "line 0 " in out and "line 1999" in out
    assert tokens.count(out) < 420


def test_json_outline_fits_budget():
    data = {"items": [{"id": i, "name": "x" * 300, "tags": list(range(50))} for i in range(500)]}
    out = compress.compress(json.dumps(data, indent=2), budget=400)
    assert tokens.count(out) <= 400
    assert "more" in out


def test_image_tokens():
    assert 1500 < tokens.image_tokens(1440, 900) < 1800
    assert tokens.image_tokens(1024, 768, "openai") == 85 + 170 * 4


def test_outline_diff():
    a = "#1 window \"A\"\n #2 button \"Save\"\n #3 field \"Name\" =\"x\""
    b = "#1 window \"A\"\n #2 button \"Save\"\n #3 field \"Name\" =\"y\""
    d = diff.outline_diff(a, b, max_ratio=0.9)
    assert d == '- #3 field "Name" ="x"\n+ #3 field "Name" ="y"'
    assert diff.outline_diff(a, a) == "(no change)"
    assert diff.outline_diff(a, "totally\ndifferent\nthing") is None


def test_dsl_parse_mixed():
    text = """# plan: look then edit
$ ls -la
I will now read the file.
read src/x.py 10:20
```sh
cd /tmp
echo hi
```
write a.txt <<EOF
hello
EOF
$ cat > b.txt <<'X'
body
X
ax press #12
done all good
$ never"""
    p = dsl.parse(text, CMDS)
    names = [a.name for a in p.actions]
    assert names == ["sh", "read", "sh", "write", "sh", "ax", "done"]
    assert p.actions[1].args == ["src/x.py", "10:20"]
    assert p.actions[2].argstr == "cd /tmp\necho hi"
    assert p.actions[3].body == "hello"
    assert p.actions[4].argstr.endswith("body\nX")
    assert p.actions[5].args == ["press", "#12"]
    assert p.actions[6].argstr == "all good"
    assert "I will now read the file." in p.notes
