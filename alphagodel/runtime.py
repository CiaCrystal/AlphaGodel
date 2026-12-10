"""Wiring helpers shared by scripts: preflight integrity, version manifests, and component factories.

Keeps scripts thin and makes the dependency graph explicit:

    preflight_integrity -> cfg -> ledger, tracer, llm -> evaluator (INNER) -> tool ctx factory -> InnerLoop
                                                       -> MetaScorer (GATE) -> OuterLoop

Owner: P1 (updated in T04).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from alphagodel.config import PROJECT_ROOT, resolve_path
from alphagodel.core.budget import BudgetLedger
from alphagodel.core.integrity import assert_intact, sha256_file
from alphagodel.core.llm import CACHE_KEY_VERSION, LLMClient, build_client
from alphagodel.core.tracelog import TraceLogger, write_json_atomic
from alphagodel.library import FactorLibrary
from alphagodel.meta.genome import Genome
from alphagodel.playbook import Playbook


@dataclass
class Runtime:
    cfg: dict
    run_dir: Path
    tracer: TraceLogger
    ledger: Optional[BudgetLedger]
    llm: LLMClient


def preflight_integrity(
    cfg: dict,
    no_manifest: bool = False,
    manifest_override: Optional[str | Path] = None,
) -> Optional[Path]:
    """Verify protected kernel SHA-256 manifest BEFORE creating paid clients or running inner/outer loops."""
    if no_manifest:
        return None
    mpath = resolve_path(str(manifest_override)) if manifest_override else resolve_path(cfg["audit"]["manifest_path"])
    assert_intact(mpath)
    return mpath


def directory_tree_sha256(root: Path) -> str:
    """Deterministic SHA-256 over relative POSIX paths and file contents in ``root``."""
    h = hashlib.sha256()
    for p in sorted(x for x in root.rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        rel = p.relative_to(root).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def git_head_info(repo_root: Path = PROJECT_ROOT) -> Dict[str, Any]:
    commit = "unknown"
    dirty = None
    try:
        r1 = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, timeout=5, check=False
        )
        if r1.returncode == 0:
            commit = r1.stdout.strip()
        r2 = subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_root, capture_output=True, text=True, timeout=5, check=False
        )
        if r2.returncode == 0:
            dirty = bool(r2.stdout.strip())
    except Exception:
        pass
    return {"commit": commit, "dirty": dirty}


def write_run_manifest(
    run_dir: Path,
    cfg: dict,
    genome_dir: Path,
    library: FactorLibrary,
    playbook: Playbook,
    *,
    mode: str,
    mock: bool = False,
    replay: bool = False,
    synthetic: bool = False,
    legacy_cache_protocol: bool = False,
    manifest_path: Optional[Path] = None,
    invocation: Optional[Dict[str, Any]] = None,
    resume: bool = False,
) -> Dict[str, Any]:
    """Persist a complete version & input manifest in ``run_dir/run_manifest.json``."""
    llm_cfg = cfg.get("llm", {})
    model = "mock" if mock else os.environ.get(llm_cfg.get("model_env", "DEEPSEEK_MODEL"), llm_cfg.get("default_model", "deepseek-flash"))
    thinking = "mock" if mock else (os.environ.get("DEEPSEEK_THINKING", llm_cfg.get("thinking")) or "default")

    if synthetic:
        data_id: Any = {"mode": "synthetic"}
    else:
        from alphagodel.core.data import AccessLevel, DataAccess

        data_id = DataAccess(cfg, AccessLevel.INNER).data_identity().to_dict()

    macro_man_path = resolve_path(cfg.get("data", {}).get("macro_dir", "data/macro")) / "macro_manifest.json"
    macro_sha = sha256_file(macro_man_path) if macro_man_path.is_file() else None
    kernel_sha = sha256_file(manifest_path) if (manifest_path and manifest_path.is_file()) else None

    lib_blob = json.dumps(library.to_dict(), sort_keys=True, ensure_ascii=False)
    pb_blob = json.dumps(playbook.to_dict(), sort_keys=True, ensure_ascii=False)
    cfg_blob = json.dumps(cfg, sort_keys=True, ensure_ascii=False, default=str)

    doc = {
        "schema_version": "run_manifest_v1",
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "mode": mode,
        "git": git_head_info(),
        "source_sha256": {
            path.relative_to(PROJECT_ROOT).as_posix(): sha256_file(path)
            for path in sorted((PROJECT_ROOT / "alphagodel").glob("*.py"))
        },
        "kernel_manifest_path": str(manifest_path) if manifest_path else None,
        "kernel_manifest_sha256": kernel_sha,
        "genome": {
            "path": str(genome_dir),
            "tree_sha256": directory_tree_sha256(genome_dir),
        },
        "config_sha256": hashlib.sha256(cfg_blob.encode("utf-8")).hexdigest(),
        "config_resolved": json.loads(cfg_blob),
        "llm_request_contract": {
            "cache_key_version": "legacy_v1" if legacy_cache_protocol else CACHE_KEY_VERSION,
            "model": model,
            "temperature": float(llm_cfg.get("temperature", 0.7)),
            "max_tokens": int(llm_cfg.get("max_tokens", 1200)),
            **({"role_max_tokens": {str(k): int(v) for k, v in llm_cfg["role_max_tokens"].items()}}
               if llm_cfg.get("role_max_tokens") else {}),
            "thinking": thinking,
            "json_mode": bool(llm_cfg.get("json_mode", True)),
            "mock": bool(mock),
            "replay": bool(replay),
            "legacy_cache_protocol": bool(legacy_cache_protocol),
        },
        "data_identity": data_id,
        "macro_manifest_sha256": macro_sha,
        "invocation": invocation or {},
        "initial_state": {
            "library_size": len(library),
            "library_sha256": hashlib.sha256(lib_blob.encode("utf-8")).hexdigest(),
            "playbook_size": len(getattr(playbook, "bullets", {})),
            "playbook_sha256": hashlib.sha256(pb_blob.encode("utf-8")).hexdigest(),
        },
    }
    path = run_dir / "run_manifest.json"
    if resume:
        recorded = json.loads(path.read_text(encoding="utf-8"))
        bound_keys = ("mode", "genome", "kernel_manifest_sha256", "source_sha256", "config_sha256", "data_identity",
                      "macro_manifest_sha256", "llm_request_contract", "invocation")
        for key in bound_keys:
            if recorded.get(key) != doc[key]:
                raise ValueError(f"Cannot resume {run_dir}: manifest field changed: {key}")
        return recorded
    write_json_atomic(path, doc)
    return doc


def prepare_run_dir(run_dir: Path, *, resume: bool = False, cache_source: Optional[str] = None) -> None:
    """Create an isolated run directory or validate a resumable run, optionally seeding its cache."""
    if resume:
        if not (run_dir / "run_manifest.json").is_file() or cache_source:
            raise ValueError("--resume requires an existing run manifest and uses the saved cache")
        return
    if run_dir.exists() and any(run_dir.iterdir()):
        raise FileExistsError(f"{run_dir} already contains artifacts; use a fresh --run-name or --resume")
    source = resolve_path(cache_source) if cache_source else None
    if source is not None and not source.is_file():
        raise FileNotFoundError(f"Cache source not found: {source}")
    run_dir.mkdir(parents=True, exist_ok=True)
    if source is not None:
        shutil.copyfile(source, run_dir / "llm_cache.jsonl")


def make_runtime(
    cfg: dict,
    mock: bool = False,
    replay: bool = False,
    run_name: Optional[str] = None,
    subcap_rmb: Optional[float] = None,
    task_key: Optional[str] = None,
    legacy_cache_protocol: bool = False,
) -> Runtime:
    exp = cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / (run_name or exp)
    run_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("trace.jsonl", "llm_cache.jsonl"):
        path = run_dir / filename
        if not path.exists():
            path.touch()
    tracer = TraceLogger(run_dir / "trace.jsonl", {"exp": exp})
    ledger = None if (mock or replay) else BudgetLedger.from_config(cfg, subcap_rmb=subcap_rmb, task_key=task_key)
    llm = build_client(
        cfg,
        run_dir / "llm_cache.jsonl",
        ledger,
        tracer,
        mock=mock,
        replay=replay,
        legacy_cache_protocol=legacy_cache_protocol,
    )
    return Runtime(cfg, run_dir, tracer, ledger, llm)


def make_inner_factory(rt: Runtime, evaluator: Any, tool_ctx_factory: Callable) -> Callable[[Genome, Playbook], Any]:
    from alphagodel.agents.inner_loop import InnerLoop

    def factory(genome: Genome, playbook: Playbook):
        return InnerLoop(rt.cfg, genome, rt.llm, evaluator, tool_ctx_factory, rt.tracer, playbook)

    return factory


def make_qlib_components(cfg: dict):
    """Real (Qlib-backed) evaluator, tool-context factory and Meta-Valid scorer."""
    from alphagodel.core.composite import MetaScorer
    from alphagodel.core.data import AccessLevel, DataAccess
    from alphagodel.core.evaluator import Evaluator
    from alphagodel.tools.context import ToolContext

    inner_data = DataAccess(cfg, AccessLevel.INNER)
    evaluator = Evaluator(cfg, inner_data)

    def tool_ctx_factory(expr: str, lib_exprs: Dict[str, str]):
        return ToolContext.from_data(cfg, inner_data, expr, lib_exprs)

    scorer = MetaScorer(cfg, DataAccess(cfg, AccessLevel.GATE))
    return evaluator, tool_ctx_factory, scorer.score


def make_smoke_run(cfg: dict, evaluator: Any, tool_ctx_factory: Callable, tmp_dir: Path) -> Callable[[Genome], List[str]]:
    """Validation stage 4: run 1 inner round of a candidate genome with the offline MockBackend (zero cost)."""
    from alphagodel.agents.inner_loop import InnerLoop

    def smoke(genome: Genome) -> List[str]:
        mock_llm = build_client(cfg, tmp_dir / f"smoke_{genome.version}.jsonl", None, None, mock=True)
        inner = InnerLoop(cfg, genome, mock_llm, evaluator, tool_ctx_factory, None, Playbook())
        res, _ = inner.run(FactorLibrary(), 1, seed=0, tag=f"smoke/{genome.version}")
        return [] if res.rounds else ["smoke run produced no round log"]

    return smoke
