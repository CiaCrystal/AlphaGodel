"""Factor library: the set of admitted factors shared across generations."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from alphagodel.schemas import FactorCard, FactorReport
from alphagodel.core.tracelog import write_json_atomic


@dataclass
class LibraryEntry:
    card: FactorCard
    report: FactorReport
    generation: int = 0


@dataclass
class FactorLibrary:
    entries: Dict[str, LibraryEntry] = field(default_factory=dict)

    # ---------- mutation ----------
    def add(self, card: FactorCard, report: FactorReport, generation: int = 0) -> None:
        self.entries[card.fid] = LibraryEntry(card, report, generation)

    def merge(self, cards_reports: List[tuple], generation: int) -> "FactorLibrary":
        new = self.snapshot()
        for card, report in cards_reports:
            new.add(card, report, generation)
        return new

    def snapshot(self) -> "FactorLibrary":
        return copy.deepcopy(self)

    # ---------- queries ----------
    def __len__(self) -> int:
        return len(self.entries)

    def fids(self) -> List[str]:
        return list(self.entries)

    def expressions(self) -> Dict[str, str]:
        return {fid: e.card.expression for fid, e in self.entries.items()}

    def get(self, fid: str) -> Optional[LibraryEntry]:
        return self.entries.get(fid)

    def summary(self, max_items: int = 12) -> Dict[str, Any]:
        """Compact, token-cheap summary injected into prompts and passed to genome policies (plain dict)."""
        items = sorted(
            self.entries.values(),
            key=lambda e: abs(e.report.rank_ic_valid) if e.report.rank_ic_valid == e.report.rank_ic_valid else 0,
            reverse=True,
        )
        return {
            "size": len(self.entries),
            "top": [
                {
                    "fid": e.card.fid,
                    "mechanism": e.card.mechanism,
                    "expression": e.card.expression,
                    "rank_ic_valid": round(e.report.rank_ic_valid, 4),
                    "tags": e.card.tags,
                }
                for e in items[:max_items]
            ],
            "mechanism_counts": _count([e.card.mechanism for e in self.entries.values()]),
        }

    # ---------- persistence ----------
    def to_dict(self) -> Dict[str, Any]:
        return {
            fid: {"card": e.card.to_dict(), "report": e.report.to_dict(), "generation": e.generation}
            for fid, e in self.entries.items()
        }

    def save(self, path: str | Path) -> None:
        write_json_atomic(Path(path), self.to_dict())

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FactorLibrary":
        lib = cls()
        for d in data.values():
            lib.add(FactorCard.from_dict(d["card"]), FactorReport.from_dict(d["report"]), d.get("generation", 0))
        return lib

    @classmethod
    def load(cls, path: str | Path) -> "FactorLibrary":
        p = Path(path)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else cls()


def _count(xs: List[str]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out
