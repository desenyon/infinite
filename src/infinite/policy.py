"""User policy: what the agent may run, which apps it may touch, and what it may spend.

~/.infinite/policy.toml (or $INFINITE_POLICY):

    [commands]
    deny    = ["git push", "\\bdd\\b"]        # regexes; never run, no prompt
    confirm = ["brew install", "pip install"] # always ask first, even in Auto mode
    allow   = ["rm -rf ./build"]              # skip the built-in risky-command prompt

    [apps]
    deny = ["Messages", "Mail", "1Password"]  # ax/app/glance never read or drive these

    [limits]
    max_cost = 0.50      # USD per run; the run stops when it is reached
    max_tokens = 400000  # prompt + output per run (for unpriced models)
    max_steps = 30

Rules are checked in the order deny > allow > confirm > built-in risky policy.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

APP_REFS = re.compile(r"""(?:application|app)\s+(?:id\s+)?["']([^"']+)["']|Application\(\s*["']([^"']+)["']\s*\)""", re.I)


@dataclass
class Policy:
    deny: list[re.Pattern] = field(default_factory=list)
    confirm: list[re.Pattern] = field(default_factory=list)
    allow: list[re.Pattern] = field(default_factory=list)
    apps: set[str] = field(default_factory=set)
    max_cost: float | None = None
    max_tokens: int | None = None
    max_steps: int | None = None
    source: str = ""

    @classmethod
    def from_dict(cls, d: dict, source: str = "") -> "Policy":
        cmds, apps, lim = d.get("commands", {}), d.get("apps", {}), d.get("limits", {})
        comp = lambda xs: [re.compile(x, re.I) for x in xs or []]
        return cls(comp(cmds.get("deny")), comp(cmds.get("confirm")), comp(cmds.get("allow")),
                   {a.lower() for a in apps.get("deny", [])},
                   lim.get("max_cost"), lim.get("max_tokens"), lim.get("max_steps"), source)

    @classmethod
    def load(cls, state_dir: str | None = None) -> "Policy | None":
        path = os.environ.get("INFINITE_POLICY") or (os.path.join(state_dir, "policy.toml") if state_dir else "")
        if not path or not os.path.exists(path):
            return None
        import tomllib

        with open(path, "rb") as f:
            return cls.from_dict(tomllib.load(f), path)

    @classmethod
    def effective(cls, state_dir: str) -> "Policy | None":
        home = os.path.abspath(os.path.expanduser(os.environ.get("INFINITE_HOME") or "~/.infinite"))
        base = cls.load(home)
        if os.path.abspath(state_dir) == home or os.environ.get("INFINITE_POLICY"):
            return base
        local = cls.load(state_dir)
        if not local:
            return base
        base = base or cls()
        # Project rules can add restrictions, never grant exceptions.
        base.deny += local.deny
        base.confirm += local.confirm
        base.apps |= local.apps
        for key in ("max_cost", "max_steps", "max_tokens"):
            choices = [getattr(p, key) for p in (base, local) if getattr(p, key) is not None]
            setattr(base, key, min(choices, default=None))
        return base

    def verdict(self, text: str) -> tuple[str, str] | None:
        """('deny'|'allow'|'confirm', rule) for the first matching rule, else None."""
        for kind, rules in (("deny", self.deny), ("allow", self.allow), ("confirm", self.confirm)):
            for r in rules:
                if r.search(text):
                    return kind, r.pattern
        return None

    def app_blocked(self, name: str | None) -> bool:
        return bool(name) and name.lower().removesuffix(".app") in self.apps

    def apps_in_script(self, script: str) -> list[str]:
        return [a or b for a, b in APP_REFS.findall(script) if self.app_blocked(a or b)]
