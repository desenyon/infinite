"""Trajectory cache: solved tasks become replayable scripts that cost zero model tokens.

Recorded steps use stable forms (`ax press @App>AXWindow:Docs[0]>AXButton:Save[0]`, role+name web
locators, shell commands); pure observations are dropped since their only consumer was the model.
Steps may contain `{param}` placeholders filled at replay time.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import tempfile
from copy import deepcopy
from dataclasses import asdict, dataclass, field

PARAM_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def normalize(task: str) -> str:
    return re.sub(r"\s+", " ", task.strip().lower()).strip(" .!?")


@dataclass
class Macro:
    name: str
    task: str
    steps: list[str]
    params: list[str] = field(default_factory=list)
    kinds: dict[str, str] = field(default_factory=dict)  # param -> literal kind (induced macros)
    created: float = field(default_factory=time.time)
    runs: int = 0
    failures: int = 0

    def render(self, values: dict[str, str] | None = None) -> list[str]:
        values = values or {}
        missing = [p for p in self.params if p not in values]
        if missing:
            raise ValueError(f"missing params: {', '.join(missing)}")
        known = set(self.params)  # `{enter}` in a term step or `{a:1}` in a script is not a param
        return [PARAM_RE.sub(lambda m: values[m.group(1)] if m.group(1) in known else m.group(0), s)
                for s in self.steps]


# Literal kinds that can become parameters, most specific first. Each also defines what a value
# bound at replay time may look like, so a task can never smuggle shell syntax into a command.
KINDS: list[tuple[str, str, str]] = [
    ("url", r"https?://[^\s'\"<>]+", r"https?://[\w\-.~:/?#\[\]@!&'()*+,;=%]+"),
    ("email", r"[\w.+-]+@[\w-]+\.[\w.-]+", r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    ("path", r"(?:~|\.{1,2})?/[\w.@%+=:,/-]*[\w/]|~", r"(?:~|\.{1,2})?/?(?:[\w.@%+=:,/-]*[\w/~])?"),
    ("quoted", r"\"[^\"\n]{1,80}\"|'[^'\n]{1,80}'", r"[^\"'`$\\;|&<>\n]{1,80}"),
    ("file", r"\b[\w-]+\.[A-Za-z0-9]{1,5}\b", r"[\w-]+(?:\.[\w-]+)*\.[A-Za-z0-9]{1,5}"),
    ("number", r"(?<![\w.])\d+(?:\.\d+)?[KMGkmg%]?(?![\w.])", r"\d+(?:\.\d+)?[KMGkmg%]?"),
]


def _occurs(val: str) -> re.Pattern:
    """A literal as a whole token: "5" matches "head -5", not "2025"."""
    return re.compile(r"(?<![\w.])" + re.escape(val) + r"(?![\w])")


def induce(task: str, steps: list[str]) -> tuple[str, list[str], dict[str, str]]:
    """Turn literals that the task and its steps share into {params}.

    "move the 5 largest files in ~/Downloads to ~/Archive" with steps that mention 5, ~/Downloads
    and ~/Archive becomes "move the {n1} largest files in {path1} to {path2}". Literals that only the
    task mentions stay text; literals only the steps use stay constants.
    Returns (template, steps, kinds by param)."""
    joined = "\n".join(steps)
    spans: list[tuple[int, int, str, str]] = []
    taken = [False] * len(task)
    for kind, pat, _ in KINDS:
        for m in re.finditer(pat, task):
            a, b = m.span()
            if any(taken[a:b]):
                continue
            lit = m.group(0)
            val = lit[1:-1] if kind == "quoted" else lit
            if len(val) < 1 or not _occurs(val).search(joined):
                continue
            for i in range(a, b):
                taken[i] = True
            spans.append((a, b, kind, val))
    if not spans:
        return task, steps, {}
    spans.sort()
    kinds: dict[str, str] = {}
    names: dict[str, str] = {}
    counter: dict[str, int] = {}
    template, last = [], 0
    for a, b, kind, val in spans:
        if val not in names:
            counter[kind] = counter.get(kind, 0) + 1
            names[val] = f"{kind}{counter[kind]}"
            kinds[names[val]] = kind
        lit = task[a:b]
        ph = "{" + names[val] + "}"
        template.append(task[last:a] + (lit[0] + ph + lit[-1] if kind == "quoted" else ph))
        last = b
    template.append(task[last:])
    # Longest values first, so "~/Downloads/x" is replaced before "~/Downloads".
    out = []
    for step in steps:
        for val in sorted(names, key=len, reverse=True):
            step = _occurs(val).sub(lambda _m, n=names[val]: "{" + n + "}", step)
        out.append(step)
    return "".join(template), out, kinds


def template_regex(template: str, kinds: dict[str, str]) -> re.Pattern:
    safe = {k: v for k, _, v in KINDS}
    seen = set()
    parts, last = [], 0
    for m in PARAM_RE.finditer(template):
        parts.append(r"\s+".join(re.escape(w) for w in template[last:m.start()].split(" ")))
        name = m.group(1)
        pattern = safe.get(kinds.get(name, ""), r"[\w./~-]+")
        parts.append(f"(?P={name})" if name in seen else f"(?P<{name}>{pattern})")
        seen.add(name)
        last = m.end()
    parts.append(r"\s+".join(re.escape(w) for w in template[last:].split(" ")))
    return re.compile(r"\s*" + "".join(parts).strip() + r"\s*[.!?]*\s*", re.I)


class MacroStore:
    def __init__(self, root: str):
        self.root = root
        self._generation = None
        os.makedirs(root, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.root, re.sub(r"[^\w.-]", "_", name) + ".json")

    def save(self, name: str, task: str, steps: list[str], kinds: dict[str, str] | None = None) -> Macro:
        if kinds is not None:
            params = sorted(kinds)
        else:  # hand-written macros: {name} placeholders, minus terminal key names like {enter}
            from .tools.term import KEYS

            params = sorted({p for s in steps for p in PARAM_RE.findall(s) if p.lower() not in KEYS})
        m = Macro(name, task, steps, params, kinds or {})
        self.put(m)
        return m

    def learn(self, task: str, steps: list[str]) -> Macro:
        """Save a finished run, generalized: shared literals become params, so variants replay too."""
        template, gsteps, kinds = induce(task, steps)
        if not kinds:
            return self.save(self.auto_name(task), task, steps, {})
        return self.save(self.auto_name(template), template, gsteps, kinds)

    def match(self, task: str) -> tuple[Macro, dict[str, str]] | None:
        """Exact task first, then induced templates whose literal slots fit the task's values."""
        m = self.lookup(task)
        if m:
            return m, {}
        best = None
        for m, regex in self._templates:
            hit = regex.fullmatch(task.strip())
            if hit:
                fixed = len(PARAM_RE.sub("", m.task))
                if best is None or fixed > best[0]:  # most specific template wins
                    best = (fixed, m, hit.groupdict())
        return (deepcopy(best[1]), best[2]) if best else None

    def put(self, m: Macro):
        with tempfile.NamedTemporaryFile("w", dir=self.root, delete=False) as f:
            json.dump(asdict(m), f, indent=1, ensure_ascii=False)
        os.replace(f.name, self._path(m.name))
        self._generation = None

    def get(self, name: str) -> Macro | None:
        try:
            with open(self._path(name)) as f:
                return Macro(**json.load(f))
        except FileNotFoundError:
            return None

    def all(self) -> list[Macro]:
        out = []
        for fn in sorted(os.listdir(self.root)):
            if fn.endswith(".json"):
                with open(os.path.join(self.root, fn)) as f:
                    out.append(Macro(**json.load(f)))
        return out

    def delete(self, name: str) -> bool:
        try:
            os.remove(self._path(name))
            return True
        except FileNotFoundError:
            return False

    def lookup(self, task: str) -> Macro | None:
        generation = os.stat(self.root).st_mtime_ns
        if generation != self._generation:
            self._exact = {}
            self._templates = []
            for m in self.all():
                if m.failures > m.runs:
                    continue
                if not m.params:
                    self._exact.setdefault(normalize(m.task), m)
                if m.kinds:
                    self._templates.append((m, template_regex(m.task, m.kinds)))
            self._generation = generation
        return deepcopy(self._exact.get(normalize(task)))

    @staticmethod
    def auto_name(task: str) -> str:
        return "auto-" + hashlib.sha1(normalize(task).encode()).hexdigest()[:10]
