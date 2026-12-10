"""Inner loop orchestration: plan -> Blue/Red debate -> engineer -> evaluate -> ReAct diagnose -> repair
-> admit -> curate. One call to ``run`` = R rounds starting from a library snapshot.

The evaluator is duck-typed: anything with ``evaluate(card, library_exprs) -> FactorReport`` works
(tests use a fake). Tool contexts are produced by ``tool_ctx_factory(expr, library_exprs)``.

Owner: P3 (diagnosis integration with P4).
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from alphagodel.agents.critic import Critic
from alphagodel.agents.curator import Curator
from alphagodel.agents.diagnostician import Diagnostician
from alphagodel.agents.engineer import Engineer
from alphagodel.agents.researcher import Researcher
from alphagodel.core import dsl
from alphagodel.core.admission import hard_bounds
from alphagodel.core.llm import LLMClient, LLMError, LLMTransportError
from alphagodel.core.tracelog import NullTracer, TraceLogger
from alphagodel.library import FactorLibrary
from alphagodel.meta.genome import Genome
from alphagodel.playbook import Playbook
from alphagodel.schemas import Diagnosis, FactorCard, FactorReport, InnerRunResult, PlanAction, RoundLog


class InnerLoop:
    def __init__(
        self,
        cfg: dict,
        genome: Genome,
        llm: LLMClient,
        evaluator: Any,
        tool_ctx_factory: Callable[[str, Dict[str, str]], Any],
        tracer: Optional[TraceLogger] = None,
        playbook: Optional[Playbook] = None,
    ):
        self.cfg = cfg
        self.icfg = cfg["inner"]
        self.genome = genome
        self.llm = llm
        self.evaluator = evaluator
        self.tool_ctx_factory = tool_ctx_factory
        self.tracer = tracer or NullTracer()
        self.playbook = playbook if playbook is not None else Playbook()
        t = self.tracer
        self.researcher, self.critic = Researcher(llm, t), Critic(llm, t)
        self.engineer, self.diagnostician, self.curator = Engineer(llm, t), Diagnostician(llm, t), Curator(llm, t)
        self.plan_fn = genome.func("policies/search_policy.py", "plan")
        self.admit_fn = genome.func("policies/admission.py", "admit")
        self.repair_fn = genome.func("policies/repair_policy.py", "repair_hints")
        self.diagnoses: Dict[str, Diagnosis] = {}

    # ------------------------------------------------------------------
    def run(
        self, library: FactorLibrary, n_rounds: int, seed: int, tag: str, round_offset: int = 0,
        *, prior_rounds: Optional[List[RoundLog]] = None,
        on_round: Optional[Callable[[RoundLog, FactorLibrary], None]] = None,
    ) -> Tuple[InnerRunResult, List[Tuple[FactorCard, FactorReport]]]:
        """Run a contiguous range and checkpoint completed rounds through an optional callback."""
        lib = library.snapshot()           # local working copy: later rounds see factors admitted earlier
        admitted: List[Tuple[FactorCard, FactorReport]] = []
        rounds: List[RoundLog] = []
        history = list(prior_rounds or [])
        calls0, cost0 = self.llm.n_calls, (self.llm.ledger.spent if self.llm.ledger else 0.0)
        for i in range(n_rounds):
            r = round_offset + i
            log = self._round(lib, r, seed, f"{tag}/r{r}", history)
            rounds.append(log)
            history.append(log)
            if log.admitted and log.fid:
                card, rep = self._last
                lib.add(card, rep)
                admitted.append((card, rep))
            if on_round is not None:
                on_round(log, lib)
            self.tracer.log("round_complete", tag=f"{tag}/r{r}", log=log.to_dict())
        res = InnerRunResult(
            genome_version=self.genome.version,
            new_factors=[c.to_dict() for c, _ in admitted],
            rounds=[x.to_dict() for x in rounds],
            cost_rmb=(self.llm.ledger.spent - cost0) if self.llm.ledger else 0.0,
            n_llm_calls=self.llm.n_calls - calls0,
        )
        return res, admitted

    # ------------------------------------------------------------------
    def _state(self, lib: FactorLibrary, r: int, seed: int, history: List[RoundLog]) -> Dict[str, Any]:
        decaying = [{"fid": fid, "decay_type": d.decay_type,
                     "rank_ic_valid": lib.get(fid).report.rank_ic_valid if lib.get(fid) else None}
                    for fid, d in self.diagnoses.items()]
        return {"round": r, "seed": seed, "library": lib.summary(),
                "recent_rounds": [h.to_dict() for h in history[-10:]][::-1], "decaying": decaying}

    def _round(self, lib: FactorLibrary, r: int, seed: int, tag: str, history: List[RoundLog]) -> RoundLog:
        t = self.tracer.child(round=r, genome=self.genome.version, tag=tag)
        plan = PlanAction.from_dict(self.plan_fn(self._state(lib, r, seed, history)))
        log = RoundLog(round_idx=r, plan=plan.to_dict())
        try:
            summary = lib.summary()
            targets = {fid: {"card": lib.get(fid).card.to_dict(),
                             "diagnosis": self.diagnoses[fid].to_dict() if fid in self.diagnoses else None}
                       for fid in plan.target_fids if lib.get(fid)}
            pb = self.playbook.render(self.icfg.get("playbook_top_n", 8))

            # 1) Blue proposes
            draft = self.researcher.propose(self.genome, plan.to_dict(), summary, pb, targets, f"{tag}/researcher")

            # 2) Red-Blue debate
            if self.icfg.get("enable_debate", True):
                passed = False
                max_debate = self.icfg.get("debate_max_rounds", 2)
                for d in range(max_debate):
                    v = self.critic.review(self.genome, draft, summary, f"{tag}/critic{d}")
                    log.critic_verdicts.append(v.verdict)
                    log.critic_issue_tags += [i[5:] for i in v.issues if i.startswith("#tag:")]
                    if v.verdict == "PASS":
                        passed = True
                        break
                    if v.verdict == "REJECT":
                        break
                    if d + 1 < max_debate:
                        draft = self.researcher.revise(self.genome, draft, v.to_dict(), plan.to_dict(), summary, pb,
                                                       f"{tag}/revise{d}")
                if not passed:
                    t.log("round_end", reason="critic did not pass", verdicts=log.critic_verdicts)
                    self._curate(log, draft, None, None, tag)
                    return log

            # 3) Engineer
            expr, errs = self.engineer.implement(self.genome, self.cfg, draft, f"{tag}/engineer",
                                                 max_retries=self.icfg.get("engineer_max_retries", 1))
            log.dsl_errors += errs
            if expr is None:
                t.log("round_end", reason="dsl failure", errors=errs)
                self._curate(log, draft, None, None, tag)
                return log
            aligned_sign = dsl.align_expected_sign(expr, draft["expected_sign"])
            card = FactorCard(fid=f"{self.genome.version}:{tag}", hypothesis=draft["hypothesis"], mechanism=draft["mechanism"],
                              expression=expr, expected_sign=aligned_sign,
                              parent_fid=(plan.target_fids[0] if plan.mode == "refine" and plan.target_fids else None),
                              genome_version=self.genome.version, tags=draft.get("tags", []))
            log.fid = card.fid

            # 4) Evaluate (kernel)
            lib_exprs = lib.expressions()
            rep = self.evaluator.evaluate(card, lib_exprs)
            t.log("evaluated", card=card.to_dict(), report=rep.to_dict())

            # 5) Diagnose (ReAct) + 6) repair
            diag = None
            if not rep.error:
                ctx = self.tool_ctx_factory(card.expression, lib_exprs)
                steps = self.icfg.get("react_max_steps", 3) if self.icfg.get("enable_react", True) else 0
                diag = self.diagnostician.diagnose(self.genome, rep, ctx, f"{tag}/diag", max_steps=steps)
                log.decay_type = diag.decay_type
                card, rep = self._maybe_repair(card, rep, diag, lib_exprs, tag, log, lib=lib)
                self.diagnoses[card.fid] = diag

            # 7) Admit (genome policy, then kernel hard bounds)
            dec = self.admit_fn(rep.to_dict(), lib.summary(), card.to_dict())
            ok, reason = bool(dec.get("admit")), str(dec.get("reason", ""))
            if ok:
                ok, reason = hard_bounds(rep, len(lib), self.cfg)
            log.admitted, log.admit_reason, log.fid = ok, reason, card.fid
            self._last = (card, rep)
            t.log("round_end", admitted=ok, reason=reason, fid=card.fid)
            self._curate(log, draft, rep, diag, tag)
            return log
        except LLMError as e:
            if isinstance(e, LLMTransportError):
                raise
            log.admitted = False
            log.admit_reason = f"llm_error: {e}"
            t.log("round_end", admitted=False, reason=f"llm_error: {e}")
            return log

    def _passes_admission(self, card: FactorCard, rep: FactorReport, lib_summary: Dict[str, Any], lib_len: int) -> bool:
        if rep.error:
            return False
        dec = self.admit_fn(rep.to_dict(), lib_summary, card.to_dict())
        if not dec.get("admit"):
            return False
        ok, _ = hard_bounds(rep, lib_len, self.cfg)
        return bool(ok)

    def _is_better_repair(
        self,
        cur_card: FactorCard,
        cur_rep: FactorReport,
        cand_card: FactorCard,
        cand_rep: FactorReport,
        lib_summary: Dict[str, Any],
        lib_len: int,
    ) -> bool:
        if cand_rep.error:
            return False
        adm_cur = self._passes_admission(cur_card, cur_rep, lib_summary, lib_len)
        adm_cand = self._passes_admission(cand_card, cand_rep, lib_summary, lib_len)
        if adm_cand and not adm_cur:
            return True
        if adm_cur and not adm_cand:
            return False
        cur_key = (int(bool(cur_rep.sign_consistent)), abs(_nz(cur_rep.rank_ic_valid)), abs(_nz(cur_rep.rank_icir_valid)))
        cand_key = (int(bool(cand_rep.sign_consistent)), abs(_nz(cand_rep.rank_ic_valid)), abs(_nz(cand_rep.rank_icir_valid)))
        return cand_key > cur_key

    def _maybe_repair(self, card, rep, diag, lib_exprs, tag, log, lib: Optional[FactorLibrary] = None):
        hints = self.repair_fn(diag.to_dict())
        lib_summary = lib.summary() if lib is not None else {}
        lib_len = len(lib) if lib is not None else len(lib_exprs)
        max_attempts = int(self.icfg.get("repair_max_attempts", 1))
        if not hints or self._passes_admission(card, rep, lib_summary, lib_len) or max_attempts < 1:
            return card, rep

        cur_card, cur_rep = card, rep
        kept_any = False
        for attempt in range(max_attempts):
            if self._passes_admission(cur_card, cur_rep, lib_summary, lib_len):
                break
            repair_tag = f"{tag}/repair" if attempt == 0 else f"{tag}/repair{attempt + 1}"
            expr2, errs = self.engineer.implement(
                self.genome, self.cfg, {"hypothesis": cur_card.hypothesis, "expected_sign": cur_card.expected_sign},
                repair_tag,
                repair={"expression": cur_card.expression, "diagnosis": diag.to_dict(), "hints": hints},
                max_retries=self.icfg.get("engineer_max_retries", 1))
            log.dsl_errors += errs
            if expr2 is None:
                continue
            neg_before = dsl.has_top_level_negation(cur_card.expression)
            neg_after = dsl.has_top_level_negation(expr2)
            sign2 = -cur_card.expected_sign if (neg_before != neg_after) else cur_card.expected_sign
            next_fid = cur_card.fid + "+fix"
            card2 = FactorCard.from_dict({
                **cur_card.to_dict(),
                "fid": next_fid,
                "expression": expr2,
                "expected_sign": sign2,
                "parent_fid": card.fid,
            })
            rep2 = self.evaluator.evaluate(card2, lib_exprs)
            better = self._is_better_repair(cur_card, cur_rep, card2, rep2, lib_summary, lib_len)
            self.tracer.log("repair", tag=tag, attempt=attempt, before=cur_rep.to_dict(), after=rep2.to_dict(),
                            kept=better, before_expression=cur_card.expression, after_expression=card2.expression,
                            before_sign=cur_card.expected_sign, after_sign=card2.expected_sign)
            if better:
                cur_card, cur_rep = card2, rep2
                kept_any = True
        log.repaired = bool(kept_any)
        return cur_card, cur_rep

    def _curate(self, log: RoundLog, draft, rep: Optional[FactorReport], diag: Optional[Diagnosis], tag: str) -> None:
        summary = {"plan": log.plan, "hypothesis": draft.get("hypothesis"), "critic": log.critic_verdicts,
                   "critic_issue_tags": log.critic_issue_tags, "dsl_errors": log.dsl_errors[-2:],
                   "report": {k: v for k, v in (rep.to_dict() if rep else {}).items()
                              if k in ("rank_ic_train", "rank_ic_valid", "rank_icir_valid", "ic_by_year", "max_corr_lib", "autocorr_1d")},
                   "diagnosis": diag.to_dict() if diag else None, "admitted": log.admitted, "reason": log.admit_reason}
        notes = self.curator.curate(self.playbook, summary, f"{tag}/curator", self.icfg.get("playbook_top_n", 8))
        self.tracer.log("playbook_update", notes=notes)


def _nz(x: float) -> float:
    return 0.0 if x is None or x != x else float(x)
