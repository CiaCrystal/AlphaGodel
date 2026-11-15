"""Kernel admission hard bounds. Genome ``admission.py`` decides first; these bounds are applied after
and can only reject. They are NOT editable by any agent."""
from __future__ import annotations

from typing import Tuple

from alphagodel.schemas import FactorReport


def hard_bounds(report: FactorReport, library_size: int, cfg: dict) -> Tuple[bool, str]:
    hb = cfg.get("admission_hard_bounds", {})
    if report.error:
        return False, "kernel: evaluation error"
    if hb.get("require_causality", True) and not report.causality_ok:
        return False, "kernel: failed causality / look-ahead check"
    if report.max_corr_lib > hb.get("max_corr_lib", 0.9):
        return False, "kernel: max_corr_lib above hard bound"
    if library_size >= hb.get("max_library_size", 60):
        return False, "kernel: library full"
    if report.rank_ic_valid != report.rank_ic_valid:
        return False, "kernel: NaN RankIC"
    return True, "kernel: ok"
