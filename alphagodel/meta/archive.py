"""Genome version archive (lineage tree) with champion pointer and optional HGM-lite parent sampling."""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Dict, List, Optional

from alphagodel.schemas import GenomeRecord


class Archive:
    def __init__(self, root: str | Path, seed_version: str = "v0"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "archive.jsonl"
        self.records: Dict[str, GenomeRecord] = {}
        self.order: List[str] = []
        self.champion_version = seed_version
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._ingest(GenomeRecord.from_dict(json.loads(line)))
        if seed_version not in self.records:
            self.add(GenomeRecord(version=seed_version, parent=None, slot_changed=None, generation=0,
                                  accepted=True, status="seed"))

    def _ingest(self, rec: GenomeRecord) -> None:
        if rec.version not in self.records:
            self.order.append(rec.version)
        self.records[rec.version] = rec
        if rec.accepted:  # seed, gate-accepted candidates and metaproductivity rollbacks all move the champion
            self.champion_version = rec.version

    def add(self, rec: GenomeRecord) -> None:
        self._ingest(rec)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")

    def next_version(self) -> str:
        return f"g{len(self.order):03d}"

    def champion(self) -> str:
        return self.champion_version

    def history(self) -> List[Dict]:
        return [self.records[v].to_dict() for v in self.order if self.records[v].status != "seed"]

    def children(self, version: str) -> List[str]:
        return [v for v in self.order if self.records[v].parent == version]

    def clade(self, version: str) -> List[str]:
        out, stack = [], [version]
        while stack:
            v = stack.pop()
            out.append(v)
            stack += self.children(v)
        return out

    def hgm_lite_select(self, rng: random.Random) -> str:
        """Thompson-sample a parent among accepted genomes by clade success (accepted / tried descendants)."""
        cands = [v for v in self.order if self.records[v].accepted]
        best, best_s = self.champion_version, -1.0
        for v in cands:
            desc = [d for d in self.clade(v) if d != v]
            a = 1 + sum(1 for d in desc if self.records[d].accepted)
            b = 1 + sum(1 for d in desc if not self.records[d].accepted)
            s = rng.betavariate(a, b)
            if s > best_s:
                best, best_s = v, s
        return best

    def to_mermaid(self) -> str:
        lines = ["flowchart TD"]
        for v in self.order:
            r = self.records[v]
            label = f"{v}" + (f"<br/>{r.slot_changed}" if r.slot_changed else "") + (
                f"<br/>t={r.t_stat:.2f}" if r.t_stat == r.t_stat else "")
            lines.append(f'    {v}["{label}"]')
            if r.parent:
                lines.append(f"    {r.parent} --> {v}")
            cls = "acc" if r.accepted else "rej"
            lines.append(f"    class {v} {cls}")
        lines += ["    classDef acc fill:#c8e6c9", "    classDef rej fill:#ffcdd2"]
        return "\n".join(lines)
