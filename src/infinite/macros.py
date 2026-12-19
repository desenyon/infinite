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
    created: float = field(default_factory=time.time)
    runs: int = 0
    failures: int = 0

    def render(self, values: dict[str, str] | None = None) -> list[str]:
        values = values or {}
        missing = [p for p in self.params if p not in values]
        if missing:
            raise ValueError(f"missing params: {', '.join(missing)}")
        return [PARAM_RE.sub(lambda m: values.get(m.group(1), m.group(0)), s) for s in self.steps]


class MacroStore:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.root, re.sub(r"[^\w.-]", "_", name) + ".json")

    def save(self, name: str, task: str, steps: list[str]) -> Macro:
        params = sorted({p for s in steps for p in PARAM_RE.findall(s)})
        m = Macro(name, task, steps, params)
        self.put(m)
        return m

    def put(self, m: Macro):
        with open(self._path(m.name), "w") as f:
            json.dump(asdict(m), f, indent=1, ensure_ascii=False)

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
        key = normalize(task)
        for m in self.all():
            if not m.params and normalize(m.task) == key and m.failures <= m.runs:
                return m
        return None

    @staticmethod
    def auto_name(task: str) -> str:
        return "auto-" + hashlib.sha1(normalize(task).encode()).hexdigest()[:10]
