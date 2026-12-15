"""Configuration loading with single-parent inheritance and deep merge.

Usage::

    from alphagodel.config import load_config, cfg_get
    cfg = load_config("configs/exp/main_rsi.yaml")
    cfg_get(cfg, "gate.tau_min")  # 1.65
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Return a new dict: ``override`` merged into ``base`` recursively (dicts merge, everything else replaces)."""
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | Path) -> Dict[str, Any]:
    """Load a YAML config, resolving ``inherit:`` (relative to the file) recursively."""
    path = Path(path)
    if not path.is_absolute():
        path = (PROJECT_ROOT / path) if not path.exists() else path.resolve()
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    parent = raw.pop("inherit", None)
    if parent:
        base = load_config((path.parent / parent).resolve())
        raw = deep_merge(base, raw)
    raw.setdefault("experiment", {}).setdefault("name", path.stem)
    return raw


def cfg_get(cfg: Dict[str, Any], dotted: str, default: Any = None) -> Any:
    """Read ``a.b.c`` from a nested dict."""
    cur: Any = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def resolve_path(p: str | Path) -> Path:
    """Resolve a project-relative path to an absolute path."""
    p = Path(p)
    return p if p.is_absolute() else PROJECT_ROOT / p
