"""Outer loop: one generation = champion run -> Meta-Agent patch -> validate -> candidate run (paired)
-> significance gate -> archive / library / playbook update -> metaproductivity reviews.

Pairing: champion and candidate start from the SAME library snapshot L_k, the SAME playbook snapshot and
the SAME planner seed k, so the gate compares incremental information, not luck in the starting state.

Owner: P1.
"""
from __future__ import annotations

import copy
import random
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from alphagodel.core.gate import gate_from_config
from alphagodel.core.integrity import assert_intact
from alphagodel.core.llm import LLMError, LLMTransportError
from alphagodel.core.tracelog import NullTracer, TraceLogger, write_json_atomic
from alphagodel.library import FactorLibrary
from alphagodel.meta import metaproductivity
from alphagodel.meta.archive import Archive
from alphagodel.meta.genome import META_SLOTS, SLOTS, Genome
from alphagodel.meta.meta_agent import MetaAgent
from alphagodel.meta.patcher import apply_and_validate
from alphagodel.meta.stats import check_prediction, summarize_rounds
from alphagodel.playbook import Playbook
from alphagodel.schemas import GenomeRecord

Scorer = Callable[[Dict[str, str]], Tuple[Any, float]]   # exprs -> (daily RankIC series on meta_valid, turnover proxy)


class OuterLoop:
    def __init__(
        self,
        cfg: dict,
        meta_agent: MetaAgent,
        inner_factory: Callable[[Genome, Playbook], Any],    # -> InnerLoop
        scorer: Scorer,
        archive: Archive,
        seed_genome_dir: Path,
        out_dir: Path,
        tracer: Optional[TraceLogger] = None,
        smoke_run: Optional[Callable[[Genome], List[str]]] = None,
        manifest_path: Optional[Path] = None,
        library: Optional[FactorLibrary] = None,
        playbook: Optional[Playbook] = None,
    ):
        self.cfg = cfg
        self.ocfg = cfg["outer"]
        self.meta_agent = meta_agent
        self.inner_factory = inner_factory
        self.scorer = scorer
        self.archive = archive
        self.seed_dir = Path(seed_genome_dir)
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.tracer = tracer or NullTracer()
        self.smoke_run = smoke_run
        self.manifest_path = manifest_path
        self.library = library if library is not None else FactorLibrary.load(self.out_dir / "library.json")
        self.playbook = playbook if playbook is not None else Playbook.load(self.out_dir / "playbook.json")
        self.pending_meta_reviews: List[str] = []
        self.rng = random.Random(cfg["project"].get("seed", 0))

    # ------------------------------------------------------------------ helpers
    def genome_dir(self, version: str) -> Path:
        return self.seed_dir if version == self.seed_dir.name else self.archive.root / version

    def load_genome(self, version: str) -> Genome:
        return Genome.load(self.genome_dir(version))

    def _inner(self, genome: Genome, k: int, tag: str):
        pb = copy.deepcopy(self.playbook)
        inner = self.inner_factory(genome, pb)
        res, admitted = inner.run(self.library, self.cfg["inner"]["rounds_per_run"], seed=k, tag=tag)
        return res, admitted, pb

    # ------------------------------------------------------------------ main
    def run(self, generations: Optional[int] = None, start_gen: int = 1) -> None:
        if self.manifest_path is not None:
            assert_intact(self.manifest_path)
        n = generations or self.ocfg["generations"]
        for k in range(start_gen, start_gen + n):
            self.generation(k)

    def generation(self, k: int) -> GenomeRecord:
        # Upfront preflight: abort BEFORE any paid champion inner run or Meta-Agent call if kernel is modified
        if self.manifest_path is not None:
            assert_intact(self.manifest_path)
        t = self.tracer.child(gen=k)
        parent_v = (self.archive.hgm_lite_select(self.rng) if self.ocfg.get("parent_selection") == "hgm_lite"
                    else self.archive.champion())
        parent = self.load_genome(parent_v)
        exp = self.cfg["experiment"]["name"]

        # 1) champion run (also provides the statistics the Meta-Agent reasons about)
        res_c, adm_c, pb_c = self._inner(parent, k, f"{exp}/g{k}/champ")
        stats_c = summarize_rounds(res_c.rounds, [r.to_dict() for _, r in adm_c])
        t.log("inner_summary", side="champ", stats=stats_c)

        # 2) choose slot + propose patch
        allow_meta = bool(self.ocfg.get("allow_recursion", True)) and k % int(self.ocfg.get("meta_slot_every", 4)) == 0
        allowed = list(SLOTS) if allow_meta else [s for s in SLOTS if s not in META_SLOTS]
        choose = parent.func("meta/slot_selector.py", "choose_slot")
        try:
            # Billing is intentionally excluded from selector inputs for cash-free replay parity.
            history = [{key: value for key, value in row.items() if key != "cost_rmb"}
                       for row in self.archive.history()]
            slot = choose({"generation": k, "allow_meta": allow_meta, "allowed_slots": allowed,
                           "stats": stats_c, "past": history})
        except Exception as e:  # a broken (self-edited) selector must not kill the run
            t.log("slot_selector_error", error=str(e))
            slot = None
        if slot not in allowed:
            slot = allowed[k % len(allowed)]
        new_v = self.archive.next_version()
        try:
            patch = self.meta_agent.propose(parent, slot, stats_c, self.archive.history(), f"{exp}/g{k}/meta")
        except LLMTransportError:
            raise
        except LLMError as e:
            rec = GenomeRecord(version=new_v, parent=parent_v, slot_changed=slot, generation=k, accepted=False,
                               status="invalid", note=str(e)[:500], cost_rmb=res_c.cost_rmb)
            self.archive.add(rec)
            self._commit(adm_c, pb_c, k)
            return rec
        val = apply_and_validate(parent, patch, self.archive.root, new_v, k, allow_meta,
                                 self.manifest_path, self.smoke_run)
        t.log("patch", version=new_v, slot=slot, patch=patch.to_dict(), valid=val.ok, problems=val.problems)

        if not val.ok:
            rec = GenomeRecord(version=new_v, parent=parent_v, slot_changed=slot, generation=k, accepted=False,
                               prediction=patch.prediction, audit_flags=val.audit_flags, status="invalid",
                               note="; ".join(val.problems)[:500], cost_rmb=res_c.cost_rmb)
            self.archive.add(rec)
            self._commit(adm_c, pb_c, k)
            return rec

        # 3) candidate run (paired) + gate
        res_n, adm_n, pb_n = self._inner(val.genome, k, f"{exp}/g{k}/cand")
        stats_n = summarize_rounds(res_n.rounds, [r.to_dict() for _, r in adm_n])
        t.log("inner_summary", side="cand", stats=stats_n)
        if self.manifest_path is not None:
            assert_intact(self.manifest_path)
        base = self.library.expressions()
        ric_c, to_c = self.scorer({**base, **{c.fid: c.expression for c, _ in adm_c}})
        ric_n, to_n = self.scorer({**base, **{c.fid: c.expression for c, _ in adm_n}})
        g = gate_from_config(ric_n, ric_c, k, self.cfg, turnover_cand=_turnover(to_n), turnover_champ=_turnover(to_c),
                             audit_clean=not val.audit_flags)
        hit = check_prediction(patch.prediction, stats_c, stats_n)
        rec = GenomeRecord(version=new_v, parent=parent_v, slot_changed=slot, generation=k, accepted=g.accepted,
                           t_stat=g.t_stat, tau_k=g.tau_k, delta_rank_ic_meta=g.mean_diff, prediction=patch.prediction,
                           prediction_hit=hit, cost_rmb=res_c.cost_rmb + res_n.cost_rmb, status="evaluated", note=g.reason)
        self.archive.add(rec)
        t.log("gate", record=rec.to_dict(), stats_champ=stats_c, stats_cand=stats_n)
        if g.accepted:
            if slot in META_SLOTS:
                self.pending_meta_reviews.append(new_v)
            self._commit(adm_n, pb_n, k)
        else:
            self._commit(adm_c, pb_c, k)
        return rec

    def _commit(self, admitted, playbook: Playbook, k: int) -> None:
        self.library = self.library.merge(admitted, generation=k)
        self.playbook = playbook
        self._review_meta_edits(k)
        self.save_checkpoint(k)

    def save_checkpoint(self, k: int) -> None:
        """Commit the library, playbook and archive state together before publishing derived files."""
        write_json_atomic(self.out_dir / "checkpoint.json", {
            "last_generation": k, "champion": self.archive.champion(),
            "library": self.library.to_dict(), "playbook": self.playbook.to_dict(),
            "archive": [self.archive.records[v].to_dict() for v in self.archive.order],
            "pending_meta_reviews": self.pending_meta_reviews, "rng_state": self.rng.getstate(),
        })
        self.library.save(self.out_dir / "library.json")
        self.playbook.save(self.out_dir / "playbook.json")

    def _review_meta_edits(self, k: int) -> None:
        window = int(self.ocfg.get("metaproductivity_window", 3))
        for v in list(self.pending_meta_reviews):
            history = [r for r in self.archive.history() if r["status"] != "rolled_back"]
            r = metaproductivity.review(history, v, window)
            if r is None:
                continue
            self.pending_meta_reviews.remove(v)
            self.tracer.log("meta_review", version=v, **r)
            if r["keep"]:
                continue
            edited = self.archive.records[v]
            original = self.load_genome(edited.parent).read(edited.slot_changed)
            champ = self.load_genome(self.archive.champion())
            rb_v = self.archive.next_version()
            champ.fork(self.archive.root, rb_v, edited.slot_changed, original, k)
            self.archive.add(GenomeRecord(version=rb_v, parent=champ.version, slot_changed=edited.slot_changed,
                                          generation=k, accepted=True, status="rolled_back",
                                          note=f"metaproductivity rollback of {v}: {r}"))


def _turnover(autocorr: float) -> Optional[float]:
    return None if autocorr is None or autocorr != autocorr else max(0.0, 1.0 - autocorr)
