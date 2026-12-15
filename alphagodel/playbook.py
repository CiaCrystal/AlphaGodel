"""Research playbook: ACE-style incrementally curated experience bullets.

The Curator agent emits *delta operations* (ADD / UPDATE / DEPRECATE) instead of rewriting the whole
playbook, which avoids "context collapse". Each bullet keeps helpful/harmful counters so the most
useful bullets are injected into prompts (top-N).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from alphagodel.core.tracelog import write_json_atomic


@dataclass
class Bullet:
    bid: str
    text: str
    tag: str = "general"          # e.g. "momentum", "liquidity", "pitfall", "a_share_rule"
    helpful: int = 0
    harmful: int = 0
    deprecated: bool = False

    @property
    def score(self) -> int:
        return self.helpful - self.harmful


@dataclass
class Playbook:
    bullets: Dict[str, Bullet] = field(default_factory=dict)
    _next: int = 0

    def apply_ops(self, ops: List[Dict[str, Any]]) -> List[str]:
        """Apply curator delta ops. Returns a list of human-readable change notes.

        op schema: {"op": "ADD", "text": str, "tag": str}
                   {"op": "UPDATE", "bid": str, "helpful": int, "harmful": int}
                   {"op": "DEPRECATE", "bid": str}
        Unknown / malformed ops are ignored (and reported).
        """
        notes = []
        for op in ops or []:
            kind = str(op.get("op", "")).upper()
            if kind == "ADD" and op.get("text"):
                self._next += 1
                bid = f"b{self._next:04d}"
                self.bullets[bid] = Bullet(bid, str(op["text"])[:400], str(op.get("tag", "general")))
                notes.append(f"ADD {bid}")
            elif kind == "UPDATE" and op.get("bid") in self.bullets:
                b = self.bullets[op["bid"]]
                b.helpful += int(op.get("helpful", 0))
                b.harmful += int(op.get("harmful", 0))
                notes.append(f"UPDATE {b.bid}")
            elif kind == "DEPRECATE" and op.get("bid") in self.bullets:
                self.bullets[op["bid"]].deprecated = True
                notes.append(f"DEPRECATE {op['bid']}")
            else:
                notes.append(f"IGNORED {op}")
        return notes

    def top(self, n: int = 8) -> List[Bullet]:
        live = [b for b in self.bullets.values() if not b.deprecated]
        return sorted(live, key=lambda b: (b.score, b.bid), reverse=True)[:n]

    def render(self, n: int = 8) -> str:
        rows = [f"- [{b.bid}|{b.tag}|+{b.helpful}/-{b.harmful}] {b.text}" for b in self.top(n)]
        return "\n".join(rows) if rows else "(empty playbook)"

    def to_dict(self) -> Dict[str, Any]:
        return {"next": self._next, "bullets": [asdict(b) for b in self.bullets.values()]}

    def save(self, path: str | Path) -> None:
        write_json_atomic(Path(path), self.to_dict())

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Playbook":
        return cls(bullets={b["bid"]: Bullet(**b) for b in data.get("bullets", [])}, _next=data.get("next", 0))

    @classmethod
    def load(cls, path: str | Path) -> "Playbook":
        p = Path(path)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else cls()
