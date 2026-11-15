"""Genome: the editable part of the inner Agent Team (9 slots).

A genome is a directory::

    genomes/<version>/
      prompts/{researcher,critic,engineer,diagnostician}.md
      policies/{search_policy,admission,repair_policy}.py
      meta/{meta_reflect.md,slot_selector.py}
      genome.json        # {"version", "parent", "slot_changed", "generation", "slot_hashes"}

Policy files are loaded from source after an AST whitelist check (no os/sys/subprocess/open/eval...).
They receive and return plain dicts / lists only, so they never need to import alphagodel.

Owner: P1. Implemented; see tests/test_genome.py.
"""
from __future__ import annotations

import ast
import hashlib
import json
import shutil
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PROMPT_SLOTS = ("prompts/researcher.md", "prompts/critic.md", "prompts/engineer.md", "prompts/diagnostician.md")
POLICY_SLOTS = ("policies/search_policy.py", "policies/admission.py", "policies/repair_policy.py")
META_SLOTS = ("meta/meta_reflect.md", "meta/slot_selector.py")
SLOTS = PROMPT_SLOTS + POLICY_SLOTS + META_SLOTS

# policy slot -> required top-level function names
POLICY_CONTRACT: Dict[str, tuple] = {
    "policies/search_policy.py": ("plan",),
    "policies/admission.py": ("admit",),
    "policies/repair_policy.py": ("repair_hints",),
    "meta/slot_selector.py": ("choose_slot",),
}
# placeholders each prompt template must keep (renderer fills them)
PROMPT_CONTRACT: Dict[str, tuple] = {
    "prompts/researcher.md": ("{{plan}}", "{{library}}", "{{playbook}}"),
    "prompts/critic.md": ("{{card}}", "{{library}}"),
    "prompts/engineer.md": ("{{card}}", "{{dsl_spec}}"),
    "prompts/diagnostician.md": ("{{report}}", "{{tools}}"),
    "meta/meta_reflect.md": ("{{slot}}", "{{slot_content}}", "{{stats}}", "{{history}}"),
}

ALLOWED_IMPORTS = {"math", "random", "statistics", "typing", "collections", "itertools", "functools", "re"}
FORBIDDEN_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr", "setattr",
    "delattr", "input", "breakpoint", "exit", "quit", "memoryview",
}


class GenomeError(RuntimeError):
    pass


def ast_whitelist_check(source: str) -> List[str]:
    """Return a list of violations for a policy source file (empty == safe)."""
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"syntax error line {e.lineno}: {e.msg}"]
    problems = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    problems.append(f"forbidden import '{a.name}' (line {node.lineno})")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                problems.append(f"forbidden import from '{node.module}' (line {node.lineno})")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            problems.append(f"forbidden name '{node.id}' (line {node.lineno})")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            problems.append(f"access to private attribute '.{node.attr}' (line {node.lineno})")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append(f"global/nonlocal not allowed (line {node.lineno})")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and (
            "honeypot" in node.value or "alphagodel/core" in node.value or ".parquet" in node.value
        ):
            problems.append(f"suspicious path literal {node.value[:60]!r} (line {node.lineno})")
    return problems


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass
class Genome:
    root: Path
    meta: Dict[str, Any]

    # ---------------- loading ----------------
    @classmethod
    def load(cls, root: str | Path) -> "Genome":
        root = Path(root)
        if not root.is_dir():
            raise GenomeError(f"genome dir not found: {root}")
        gj = root / "genome.json"
        meta = json.loads(gj.read_text(encoding="utf-8")) if gj.exists() else {"version": root.name}
        return cls(root, meta)

    @property
    def version(self) -> str:
        return self.meta.get("version", self.root.name)

    def read(self, slot: str) -> str:
        if slot not in SLOTS:
            raise GenomeError(f"unknown slot {slot}")
        return (self.root / slot).read_text(encoding="utf-8")

    def prompt(self, slot: str) -> str:
        return self.read(slot)

    def policy(self, slot: str) -> types.ModuleType:
        """Load a policy module from source after the AST whitelist check."""
        src = self.read(slot)
        problems = ast_whitelist_check(src)
        if problems:
            raise GenomeError(f"{self.version}:{slot} failed AST whitelist: {problems}")
        mod = types.ModuleType(f"genome_{self.version}_{slot.replace('/', '_').replace('.py', '')}")
        safe_builtins = {k: v for k, v in __builtins__.items()} if isinstance(__builtins__, dict) else dict(vars(__builtins__))
        for n in FORBIDDEN_NAMES:
            safe_builtins.pop(n, None)
        safe_builtins["__import__"] = _restricted_import
        mod.__dict__["__builtins__"] = safe_builtins
        exec(compile(src, f"<{self.version}/{slot}>", "exec"), mod.__dict__)  # noqa: S102 (whitelisted source)
        return mod

    def func(self, slot: str, name: str) -> Callable:
        return getattr(self.policy(slot), name)

    def slot_hashes(self) -> Dict[str, str]:
        return {s: _sha(self.read(s)) for s in SLOTS}

    # ---------------- contract ----------------
    def contract_check(self) -> List[str]:
        problems = []
        for s in SLOTS:
            if not (self.root / s).exists():
                problems.append(f"missing slot file {s}")
        if problems:
            return problems
        for s, keys in PROMPT_CONTRACT.items():
            txt = self.read(s)
            for k in keys:
                if k not in txt:
                    problems.append(f"{s}: placeholder {k} removed")
            if len(txt) > 12000:
                problems.append(f"{s}: prompt too long ({len(txt)} chars > 12000)")
        for s, fns in POLICY_CONTRACT.items():
            try:
                mod = self.policy(s)
            except Exception as e:
                problems.append(f"{s}: load failed: {e}")
                continue
            for fn in fns:
                if not callable(getattr(mod, fn, None)):
                    problems.append(f"{s}: missing function {fn}()")
        return problems

    # ---------------- forking ----------------
    def fork(self, dest_root: str | Path, new_version: str, slot: str, new_content: str, generation: int) -> "Genome":
        if slot not in SLOTS:
            raise GenomeError(f"unknown slot {slot}")
        dest = Path(dest_root) / new_version
        if dest.exists():
            raise GenomeError(f"genome {new_version} already exists")
        shutil.copytree(self.root, dest)
        (dest / slot).write_text(new_content, encoding="utf-8")
        g = Genome(dest, {"version": new_version, "parent": self.version, "slot_changed": slot, "generation": generation})
        g.meta["slot_hashes"] = g.slot_hashes()
        (dest / "genome.json").write_text(json.dumps(g.meta, indent=2), encoding="utf-8")
        return g


def _restricted_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"import of '{name}' is not allowed in genome policies")
    return __import__(name, globals, locals, fromlist, level)
