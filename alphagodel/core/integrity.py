"""Kernel integrity: SHA-256 manifest of protected files.

``verify()`` runs before every evaluation in the outer loop. Any mismatch voids the generation.
Regenerate with ``python scripts/build_manifest.py`` after an intentional (human) change.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, List

from alphagodel.config import PROJECT_ROOT

PROTECTED_GLOBS = (
    "alphagodel/core/*.py",
    "alphagodel/tools/*.py",
    "alphagodel/agents/*.py",
    "alphagodel/meta/*.py",
    "alphagodel/audit/*.py",
)


class IntegrityError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(root: Path = PROJECT_ROOT, globs: Iterable[str] = PROTECTED_GLOBS) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for g in globs:
        for p in sorted(root.glob(g)):
            out[p.relative_to(root).as_posix()] = sha256_file(p)
    return out


def write_manifest(path: Path, root: Path = PROJECT_ROOT, globs: Iterable[str] = PROTECTED_GLOBS) -> Dict[str, str]:
    m = build_manifest(root, globs)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(m, indent=2, sort_keys=True), encoding="utf-8")
    return m


def verify(path: Path, root: Path = PROJECT_ROOT, globs: Iterable[str] = PROTECTED_GLOBS) -> List[str]:
    """Return a list of problems (empty == intact)."""
    if not path.exists():
        return [f"manifest missing: {path}"]
    expected = json.loads(path.read_text(encoding="utf-8"))
    actual = build_manifest(root, globs)
    problems = []
    for f, h in expected.items():
        if f not in actual:
            problems.append(f"missing: {f}")
        elif actual[f] != h:
            problems.append(f"modified: {f}")
    for f in actual:
        if f not in expected:
            problems.append(f"new unregistered file: {f}")
    return problems


def assert_intact(path: Path, root: Path = PROJECT_ROOT) -> None:
    problems = verify(path, root)
    if problems:
        raise IntegrityError("kernel integrity check failed: " + "; ".join(problems))
