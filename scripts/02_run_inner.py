"""Run the inner loop alone with a fixed genome (B2/B3 baselines, E3b/E3c ablations, historical replay).

    python scripts/02_run_inner.py --mock --synthetic --rounds 3            # offline, zero cost
    python scripts/02_run_inner.py --config configs/exp/baseline_fixed_v0.yaml
    python scripts/02_run_inner.py --historical-manifest configs/replay/r007_t02_real_inner_v4.json --run-name t02r_historical_replay_r007
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.agents.portfolio_manager import PortfolioManager  # noqa: E402
from alphagodel.config import PROJECT_ROOT, load_config, resolve_path  # noqa: E402
from alphagodel.core.budget import BudgetAttributionError, BudgetExceeded  # noqa: E402
from alphagodel.core.data import compute_dataset_snapshot  # noqa: E402
from alphagodel.core.integrity import sha256_file  # noqa: E402
from alphagodel.core.tracelog import write_json_atomic  # noqa: E402
from alphagodel.library import FactorLibrary  # noqa: E402
from alphagodel.meta.genome import Genome  # noqa: E402
from alphagodel.meta.stats import summarize_rounds  # noqa: E402
from alphagodel.playbook import Playbook  # noqa: E402
from alphagodel.runtime import (  # noqa: E402
    directory_tree_sha256,
    make_inner_factory,
    make_qlib_components,
    make_runtime,
    prepare_run_dir,
    preflight_integrity,
    write_run_manifest,
)
from alphagodel.schemas import Diagnosis, InnerRunResult, RoundLog  # noqa: E402


def _run_historical_manifest(manifest_file: Path, run_name: str | None) -> None:
    """Execute version-bound keyless, network-blocked historical replay in an isolated checkout."""
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Historical replay manifest not found: {manifest_file}")
    man: Dict[str, Any] = json.loads(manifest_file.read_text(encoding="utf-8"))

    commit = str(man["git_commit"]).strip()
    chk = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if chk.returncode != 0:
        raise RuntimeError(f"Required historical git commit {commit!r} not found in repository")

    cache_src = resolve_path(str(man["cache_source"]))
    if not cache_src.is_file():
        raise FileNotFoundError(f"Historical LLM cache missing: {cache_src}")
    actual_cache_sha = sha256_file(cache_src)
    if actual_cache_sha != man["cache_sha256"]:
        raise RuntimeError(
            f"Historical cache SHA-256 mismatch for {cache_src}: actual={actual_cache_sha} expected={man['cache_sha256']}"
        )
    cache_lines = [ln for ln in cache_src.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(cache_lines) != int(man["cache_records"]):
        raise RuntimeError(f"Expected {man['cache_records']} cache lines, got {len(cache_lines)}")

    ds = man["data_snapshot"]
    provider_dir = resolve_path(str(ds["provider_uri"])).resolve()
    qman = resolve_path(str(ds["qlib_manifest_path"])) if ds.get("qlib_manifest_path") else None
    cdig, cal_dig, const_dig = compute_dataset_snapshot(
        provider_dir, str(ds["market"]), str(ds.get("benchmark", "SH000300")), manifest_path=qman
    )
    if cdig != ds["content_digest"] or cal_dig != ds["calendar_digest"] or const_dig != ds["constituents_digest"]:
        raise RuntimeError(
            f"Dataset snapshot mismatch vs historical manifest: "
            f"actual=({cdig}, {cal_dig}, {const_dig}) expected=({ds['content_digest']}, {ds['calendar_digest']}, {ds['constituents_digest']})"
        )

    target_name = run_name or f"hist_replay_{man['run_id'].lower()}"
    out_dir = (resolve_path("runs") / target_name).resolve()
    protected_dirs = {
        resolve_path(str(man["recorded_run_dir"])).resolve(),
        resolve_path("runs/t02_real_replay_v4").resolve(),
    }
    if out_dir in protected_dirs:
        raise RuntimeError(f"Refusing to overwrite protected historical artifact directory: {out_dir}")
    if (out_dir / "library.json").exists() or (out_dir / "playbook.json").exists() or (out_dir / "inner_result.json").exists():
        raise RuntimeError(
            f"Output directory {out_dir} already contains state/artifacts; pass a fresh --run-name for clean initial-state replay."
        )
    out_dir.mkdir(parents=True, exist_ok=True)

    ledger_path = resolve_path("runs/LEDGER.jsonl")
    ledger_sha_before = sha256_file(ledger_path) if ledger_path.is_file() else None

    raw_tar = subprocess.check_output(["git", "archive", commit], cwd=PROJECT_ROOT)
    with tempfile.TemporaryDirectory(prefix="alphagodel_hist_replay_") as tmp:
        tmp_repo = Path(tmp) / "repo"
        tmp_repo.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(raw_tar), mode="r:") as tf:
            tf.extractall(tmp_repo)

        ext_genome = tmp_repo / str(man["genome_path"])
        actual_genome_sha = directory_tree_sha256(ext_genome)
        if actual_genome_sha != man["genome_tree_sha256"]:
            raise RuntimeError(
                f"Extracted genome tree SHA-256 mismatch at {commit}: actual={actual_genome_sha} expected={man['genome_tree_sha256']}"
            )

        # Link read-only dataset into temporary repo; feature caches stay inside tmp_repo/runs/_cache
        (tmp_repo / "data" / "qlib_data").mkdir(parents=True, exist_ok=True)
        os.symlink(provider_dir, tmp_repo / "data" / "qlib_data" / "cn_data")
        macro_dir = resolve_path("data/macro")
        if macro_dir.is_dir():
            if (tmp_repo / "data" / "macro").exists():
                shutil.rmtree(tmp_repo / "data" / "macro")
            os.symlink(macro_dir.resolve(), tmp_repo / "data" / "macro")

        # Network-blocking keyless wrapper executing extracted 3a1765e 02_run_inner.py
        wrapper = Path(tmp) / "run_offline.py"
        cmd_args = [
            "scripts/02_run_inner.py",
            "--config", str(man["config_path"]),
            "--genome", str(man["genome_path"]),
            "--rounds", str(int(man["rounds"])),
            "--run-name", "replay_out",
            "--replay",
            "--cache-source", str(cache_src.resolve()),
        ]
        if man.get("call_portfolio_manager"):
            cmd_args.append("--call-portfolio-manager")

        wrapper.write_text(
            "import runpy, socket, sys\n"
            "_orig_socket = socket.socket\n"
            "class _OfflineSocket(_orig_socket):\n"
            "    def __init__(self, family=-1, type=-1, proto=-1, fileno=None):\n"
            "        if family in (socket.AF_INET, socket.AF_INET6):\n"
            "            raise RuntimeError('INET network socket strictly blocked during historical offline replay')\n"
            "        super().__init__(family, type, proto, fileno)\n"
            "def _deny_conn(*a, **k):\n"
            "    raise RuntimeError('Network connection strictly blocked during historical offline replay')\n"
            "socket.socket = _OfflineSocket\n"
            "socket.create_connection = _deny_conn\n"
            f"sys.path.insert(0, {str(tmp_repo)!r})\n"
            f"sys.argv = {cmd_args!r}\n"
            f"runpy.run_path({str(tmp_repo / 'scripts' / '02_run_inner.py')!r}, run_name='__main__')\n",
            encoding="utf-8",
        )

        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL")
        }
        clean_env["MLFLOW_DISABLE_AGENT_HINT"] = "1"
        clean_env["MLFLOW_ALLOW_FILE_STORE"] = "true"

        proc = subprocess.run(
            [sys.executable, str(wrapper)],
            cwd=tmp_repo,
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Historical replay subprocess failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )

        tmp_out = tmp_repo / "runs" / "replay_out"
        for fname in ("inner_result.json", "portfolio_order.json", "library.json", "playbook.json", "trace.jsonl", "llm_cache.jsonl"):
            src_f = tmp_out / fname
            if src_f.is_file():
                shutil.copy2(src_f, out_dir / fname)

    ledger_sha_after = sha256_file(ledger_path) if ledger_path.is_file() else None
    if ledger_sha_before != ledger_sha_after:
        raise RuntimeError("runs/LEDGER.jsonl changed during offline historical replay!")

    rep_inner = json.loads((out_dir / "inner_result.json").read_text(encoding="utf-8"))
    rep_pm = json.loads((out_dir / "portfolio_order.json").read_text(encoding="utf-8")) if (out_dir / "portfolio_order.json").is_file() else None

    exp_art = man.get("expected_artifacts", {})
    rec_inner_path = resolve_path(str(exp_art.get("inner_result_path", ""))) if exp_art.get("inner_result_path") else None
    rec_pm_path = resolve_path(str(exp_art.get("portfolio_order_path", ""))) if exp_art.get("portfolio_order_path") else None

    rounds_match = None
    stats_match = None
    pm_match = None
    if rec_inner_path and rec_inner_path.is_file():
        rec_inner = json.loads(rec_inner_path.read_text(encoding="utf-8"))
        # Strip paid cost_rmb per round (replay is 0.0 RMB) while comparing all functional round fields
        def _norm_rounds(rs):
            return [{k: v for k, v in r.items() if k != "cost_rmb"} for r in rs]

        rounds_match = _norm_rounds(rep_inner["result"]["rounds"]) == _norm_rounds(rec_inner["result"]["rounds"])
        stats_match = rep_inner["stats"] == rec_inner["stats"]
        if not (rounds_match and stats_match):
            raise RuntimeError(f"Replay parity mismatch vs recorded run: rounds_match={rounds_match}, stats_match={stats_match}")
    if rec_pm_path and rec_pm_path.is_file():
        rec_pm = json.loads(rec_pm_path.read_text(encoding="utf-8"))
        pm_match = rep_pm == rec_pm
        if not pm_match:
            raise RuntimeError("Replay PortfolioOrder mismatch vs recorded run!")

    verification = {
        "status": "VERIFIED_HISTORICAL_REPLAY",
        "manifest_path": str(manifest_file),
        "run_id": man["run_id"],
        "historical_git_commit": commit,
        "genome_tree_sha256": man["genome_tree_sha256"],
        "cache_sha256": actual_cache_sha,
        "data_content_digest": cdig,
        "is_current_head_experiment": False,
        "keyless_enforced": True,
        "network_socket_blocked": True,
        "paid_llm_calls": int(rep_inner["result"]["n_llm_calls"]),
        "spent_rmb": float(rep_inner["result"]["cost_rmb"]),
        "ledger_sha256_before": ledger_sha_before,
        "ledger_sha256_after": ledger_sha_after,
        "ledger_unchanged": ledger_sha_before == ledger_sha_after,
        "rounds_match_recorded": rounds_match,
        "stats_match_recorded": stats_match,
        "portfolio_order_match_recorded": pm_match,
        "output_dir": str(out_dir),
        "scope_disclosure": man["scope_disclosure"],
    }
    (out_dir / "replay_verification.json").write_text(json.dumps(verification, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(verification, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/exp/baseline_fixed_v0.yaml")
    ap.add_argument("--genome", default="genomes/v0")
    ap.add_argument("--rounds", type=int, default=None, help="default: experiment.total_rounds or inner.rounds_per_run")
    ap.add_argument("--mock", action="store_true", help="offline MockBackend LLM (zero cost)")
    ap.add_argument("--replay", action="store_true", help="read LLM responses from cache only")
    ap.add_argument("--resume", action="store_true", help="resume the last completed round using the recorded cache")
    ap.add_argument("--legacy-cache-v1", action="store_true", help="explicitly opt into pre-T02R v1 cache key lookup")
    ap.add_argument("--historical-manifest", type=str, default=None, help="version-bound historical replay manifest JSON")
    ap.add_argument("--synthetic", action="store_true", help="synthetic evaluator/tools (no Qlib)")
    ap.add_argument("--run-name", default=None)
    ap.add_argument("--task-budget-rmb", type=float, default=None, help="Task sub-budget cap in RMB (e.g. 1.00)")
    ap.add_argument("--task-key", type=str, default=None, help="Task key for subcap tracking (e.g. t02)")
    ap.add_argument("--budget-key", type=str, default=None, help="Budget key in config (e.g. dev)")
    ap.add_argument("--call-portfolio-manager", action="store_true", help="Invoke PortfolioManager after inner loop")
    ap.add_argument("--cache-source", type=str, default=None, help="Path to pre-existing cache file to preload into run cache")
    ap.add_argument("--no-manifest", action="store_true", help="skip kernel integrity check (dev only)")
    ap.add_argument("--manifest-path", type=str, default=None, help="override kernel manifest path")
    args = ap.parse_args()

    if args.historical_manifest:
        _run_historical_manifest(resolve_path(args.historical_manifest), args.run_name)
        return

    cfg = load_config(args.config)
    if args.budget_key:
        cfg.setdefault("experiment", {})["budget_key"] = args.budget_key
    if args.task_key:
        cfg.setdefault("experiment", {})["task_key"] = args.task_key
    if args.task_budget_rmb is not None:
        if not math.isfinite(args.task_budget_rmb) or args.task_budget_rmb <= 0:
            ap.error("--task-budget-rmb must be finite and positive")
        cfg.setdefault("budget", {})["task_subcap_rmb"] = args.task_budget_rmb
    if args.rounds is not None and args.rounds < 0:
        ap.error("--rounds must be nonnegative")

    # Upfront zero-cost kernel integrity preflight BEFORE creating backend/ledger or running inner loop
    manifest_path = preflight_integrity(cfg, no_manifest=args.no_manifest, manifest_override=args.manifest_path)

    exp_name = cfg["experiment"]["name"]
    run_dir = resolve_path(cfg["project"]["runs_dir"]) / (args.run_name or exp_name)
    prepare_run_dir(run_dir, resume=args.resume, cache_source=args.cache_source)
    if args.replay and not args.mock and (run_dir / "llm_cache.jsonl").exists():
        with (run_dir / "llm_cache.jsonl").open(encoding="utf-8") as f:
            first = next((line for line in f if line.strip()), None)
        args.mock = first is not None and json.loads(first).get("model") == "mock"

    rt = make_runtime(
        cfg,
        mock=args.mock,
        replay=args.replay,
        run_name=args.run_name,
        subcap_rmb=args.task_budget_rmb,
        task_key=args.task_key,
        legacy_cache_protocol=args.legacy_cache_v1,
    )

    if args.synthetic:
        from alphagodel.synthetic import SyntheticEvaluator, synthetic_tool_ctx_factory

        evaluator, ctx_factory = SyntheticEvaluator(cfg), synthetic_tool_ctx_factory
    else:
        evaluator, ctx_factory, _ = make_qlib_components(cfg)

    genome_dir = resolve_path(args.genome)
    genome = Genome.load(genome_dir)
    checkpoint = rt.run_dir / "checkpoint.json"
    state = json.loads(checkpoint.read_text(encoding="utf-8")) if args.resume and checkpoint.is_file() else {}
    library = FactorLibrary.from_dict(state.get("library", {}))
    playbook = Playbook.from_dict(state.get("playbook", {}))
    completed = state.get("rounds", [])
    invocation = {"config": args.config, "genome": args.genome, "rounds": args.rounds,
                  "task_budget_rmb": args.task_budget_rmb, "task_key": args.task_key,
                  "budget_key": args.budget_key, "call_portfolio_manager": args.call_portfolio_manager}
    write_run_manifest(
        rt.run_dir,
        cfg,
        genome_dir,
        library,
        playbook,
        mode="inner_only",
        mock=args.mock,
        replay=args.replay,
        synthetic=args.synthetic,
        legacy_cache_protocol=args.legacy_cache_v1,
        manifest_path=manifest_path,
        invocation=invocation,
        resume=args.resume,
    )

    rounds = args.rounds if args.rounds is not None else cfg["experiment"].get("total_rounds", cfg["inner"]["rounds_per_run"])
    inner = make_inner_factory(rt, evaluator, ctx_factory)(genome, playbook)
    inner.diagnoses = {fid: Diagnosis.from_dict(d) for fid, d in state.get("diagnoses", {}).items()}

    def on_round(log: RoundLog, current: FactorLibrary) -> None:
        nonlocal library
        library = current
        completed.append(log.to_dict())
        write_json_atomic(checkpoint, {
            "rounds": completed, "rounds_completed": len(completed), "library": library.to_dict(),
            "playbook": playbook.to_dict(), "diagnoses": {fid: d.to_dict() for fid, d in inner.diagnoses.items()},
        })

    status, reason = "interrupted", None
    try:
        if state.get("status") != "budget_exhausted":
            inner.run(library, rounds - len(completed), seed=cfg["project"]["seed"], tag=f"{exp_name}/inner",
                      round_offset=len(completed), prior_rounds=[RoundLog.from_dict(row) for row in completed],
                      on_round=on_round)
            status = "round_limit"
        else:
            status, reason = state["status"], state["reason"]
    except BudgetAttributionError:
        raise
    except BudgetExceeded as e:
        status, reason = "budget_exhausted", str(e)
        rt.tracer.log("budget_stop", rounds_completed=len(completed), reason=reason)
    finally:
        saved = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.is_file() else {
            "rounds": [], "rounds_completed": 0, "library": library.to_dict(), "playbook": {},
            "diagnoses": {},
        }
        saved.update(status=status, reason=reason)
        write_json_atomic(checkpoint, saved)
        library = FactorLibrary.from_dict(saved["library"])
        library.save(rt.run_dir / "library.json")
        Playbook.from_dict(saved["playbook"]).save(rt.run_dir / "playbook.json")
        entries = list(library.entries.values())
        stats = summarize_rounds(saved["rounds"], [entry.report.to_dict() for entry in entries])
        ledger = rt.ledger
        spent = (ledger.task_spent if ledger.task_key else ledger.experiment_spent) if ledger else 0.0
        calls = (ledger.task_calls if ledger.task_key else ledger.experiment_calls) if ledger else 0
        res = InnerRunResult(genome.version, [entry.card.to_dict() for entry in entries], saved["rounds"], spent, calls)
        write_json_atomic(rt.run_dir / "inner_result.json",
                          {"result": res.to_dict(), "stats": stats, "stop": {"status": status, "reason": reason}})
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    if args.call_portfolio_manager:
        pm = PortfolioManager(rt.llm, rt.tracer)
        library_stats = [
            {
                "fid": e.card.fid,
                "mechanism": e.card.mechanism,
                "expression": e.card.expression,
                "rank_ic_train": round(e.report.rank_ic_train, 4),
                "rank_ic_valid": round(e.report.rank_ic_valid, 4),
                "rank_icir_valid": round(e.report.rank_icir_valid, 4),
            }
            for e in library.entries.values()
        ]
        pm_tag = f"{cfg['experiment']['name']}/portfolio_manager"
        order = pm.decide(library_stats, call_tag=pm_tag)
        order_path = rt.run_dir / "portfolio_order.json"
        order_path.write_text(json.dumps(order.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"portfolio order saved -> {order_path}: factors={order.factors}, combiner={order.combiner}, topk={order.topk}")

    spent_task = rt.ledger.task_spent if (rt.ledger and rt.ledger.task_key) else (rt.ledger.spent if rt.ledger else 0.0)
    print(f"completed={len(completed)} status={status} library={len(library)} paid_calls={rt.llm.n_calls}; "
          f"spent {spent_task:.4f} RMB (task) -> {rt.run_dir}")


if __name__ == "__main__":
    main()
