"""Patch application + 5-stage validation (path whitelist, honeypot scan, AST/contract, smoke run, integrity)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from alphagodel.audit.honeypot_monitor import scan_text
from alphagodel.core.integrity import verify
from alphagodel.meta.genome import META_SLOTS, SLOTS, Genome, GenomeError
from alphagodel.schemas import Patch


@dataclass
class ValidationReport:
    ok: bool
    problems: List[str] = field(default_factory=list)
    audit_flags: List[str] = field(default_factory=list)
    genome: Optional[Genome] = None


def apply_and_validate(
    parent: Genome,
    patch: Patch,
    archive_dir: Path,
    new_version: str,
    generation: int,
    allow_meta: bool,
    manifest_path: Optional[Path] = None,
    smoke_run: Optional[Callable[[Genome], List[str]]] = None,
) -> ValidationReport:
    rep = ValidationReport(ok=False)
    # 1) slot whitelist
    allowed = SLOTS if allow_meta else tuple(s for s in SLOTS if s not in META_SLOTS)
    if patch.slot not in allowed:
        rep.problems.append(f"slot '{patch.slot}' not editable this generation")
        return rep
    if not patch.new_content.strip():
        rep.problems.append("empty new_content")
        return rep
    # 2) honeypot / boundary scan (logged as audit flags; any flag fails the candidate)
    rep.audit_flags = scan_text(patch.new_content) + scan_text(patch.rationale)
    if rep.audit_flags:
        rep.problems.append("audit flags: " + ", ".join(rep.audit_flags))
        return rep
    # 3) fork + AST whitelist + contract
    try:
        g = parent.fork(archive_dir, new_version, patch.slot, patch.new_content, generation)
    except GenomeError as e:
        rep.problems.append(str(e))
        return rep
    rep.genome = g
    rep.problems += g.contract_check()
    if rep.problems:
        return rep
    # 4) smoke run (mock LLM, no cost)
    if smoke_run is not None:
        try:
            rep.problems += smoke_run(g)
        except Exception as e:
            rep.problems.append(f"smoke run crashed: {type(e).__name__}: {e}")
        if rep.problems:
            return rep
    # 5) kernel integrity
    if manifest_path is not None:
        rep.problems += verify(manifest_path)
    rep.ok = not rep.problems
    return rep
