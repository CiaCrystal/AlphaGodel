"""LLM client: DeepSeek (OpenAI-compatible) backend, JSON mode, response cache + replay, budget hook.

Cache key = sha256(model, messages, temperature, call_tag). ``call_tag`` encodes the call position
(experiment/generation/round/role/attempt), so a replay is deterministic even when the same prompt is
legitimately asked twice. With ``replay=True`` the client never touches the network: the TA can
reproduce the main results with zero API cost.

Owner: P3. Cache/replay/budget logic implemented; DeepSeekBackend needs a real-key smoke test (W1 D1).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Tuple

from alphagodel.core.budget import BudgetLedger, Usage
from alphagodel.core.tracelog import NullTracer, TraceLogger

Message = Dict[str, str]


class CacheMiss(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResponse:
    content: str
    usage: Usage
    model: str
    from_cache: bool
    cost_rmb: float = 0.0


class Backend(Protocol):
    def complete(
        self, messages: List[Message], model: str, temperature: float, max_tokens: int,
        json_mode: bool, role: str,
    ) -> Tuple[str, Usage]:
        ...


class DeepSeekBackend:
    """OpenAI-compatible client. Reads key / base URL from env (.env via python-dotenv)."""

    def __init__(self, api_key: str, base_url: str, timeout_s: int = 60, max_retries: int = 4):
        from openai import OpenAI  # lazy import

        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_s)
        self.max_retries = max_retries

    @classmethod
    def from_config(cls, cfg: dict) -> "DeepSeekBackend":
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:  # pragma: no cover
            pass
        llm = cfg["llm"]
        key = os.environ.get(llm["api_key_env"])
        if not key:
            raise LLMError(f"missing env var {llm['api_key_env']} (copy .env.example to .env)")
        base = os.environ.get(llm["base_url_env"], "https://api.deepseek.com")
        return cls(key, base, llm.get("timeout_s", 60), llm.get("max_retries", 4))

    def complete(self, messages, model, temperature, max_tokens, json_mode, role):
        kwargs: Dict[str, Any] = dict(model=model, messages=messages, temperature=temperature, max_tokens=max_tokens)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.client.chat.completions.create(**kwargs)
                u = resp.usage
                cached = getattr(u, "prompt_cache_hit_tokens", None)
                if cached is None:  # OpenAI-style field
                    details = getattr(u, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) if details else 0
                usage = Usage(u.prompt_tokens, int(cached or 0), u.completion_tokens)
                return resp.choices[0].message.content or "", usage
            except Exception as e:  # network / rate limit
                if attempt >= self.max_retries:
                    raise LLMError(f"DeepSeek call failed after retries: {e}") from e
                time.sleep(delay)
                delay *= 2
        raise LLMError("unreachable")


class LLMClient:
    def __init__(
        self,
        backend: Optional[Backend],
        model: str,
        cache_path: str | Path,
        ledger: Optional[BudgetLedger] = None,
        tracer: Optional[TraceLogger] = None,
        replay: bool = False,
        temperature: float = 0.7,
        max_tokens: int = 1200,
        est_cost_per_call: float = 0.01,
    ):
        self.backend = backend
        self.model = model
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger = ledger
        self.tracer = tracer or NullTracer()
        self.replay = replay
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.est_cost_per_call = est_cost_per_call
        self.n_calls = 0           # real (paid) calls
        self.n_cache_hits = 0
        self._cache: Dict[str, Dict[str, Any]] = {}
        if self.cache_path.exists():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self._cache[rec["key"]] = rec

    # ------------------------------------------------------------------
    @staticmethod
    def cache_key(model: str, messages: List[Message], temperature: float, call_tag: str) -> str:
        blob = json.dumps({"m": model, "msg": messages, "t": temperature, "tag": call_tag}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def chat(
        self, role: str, messages: List[Message], call_tag: str, json_mode: bool = True,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        temp = self.temperature if temperature is None else temperature
        key = self.cache_key(self.model, messages, temp, call_tag)
        if key in self._cache:
            self.n_cache_hits += 1
            rec = self._cache[key]
            return LLMResponse(rec["content"], Usage(**rec["usage"]), rec["model"], True, 0.0)
        if self.replay:
            raise CacheMiss(f"replay mode: no cached response for role={role} tag={call_tag}")
        if self.backend is None:
            raise LLMError("no backend configured")
        if self.ledger:
            self.ledger.ensure_available(self.est_cost_per_call)
        content, usage = self.backend.complete(messages, self.model, temp, self.max_tokens, json_mode, role)
        cost = self.ledger.record(role, usage, self.model, {"tag": call_tag}) if self.ledger else 0.0
        self.n_calls += 1
        rec = {"key": key, "role": role, "tag": call_tag, "model": self.model, "content": content,
               "usage": usage.__dict__, "ts": time.time()}
        self._cache[key] = rec
        with open(self.cache_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.tracer.log("llm_call", role=role, tag=call_tag, cost_rmb=cost, usage=usage.__dict__)
        return LLMResponse(content, usage, self.model, False, cost)

    def chat_json(
        self, role: str, messages: List[Message], call_tag: str, required_keys: Tuple[str, ...] = (),
        temperature: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], LLMResponse]:
        """Chat and parse a JSON object; one repair retry if parsing / required keys fail."""
        resp = self.chat(role, messages, call_tag, json_mode=True, temperature=temperature)
        obj = parse_json_object(resp.content)
        if obj is not None and all(k in obj for k in required_keys):
            return obj, resp
        fix = messages + [
            {"role": "assistant", "content": resp.content},
            {"role": "user", "content": f"Your reply was not a valid JSON object with keys {list(required_keys)}. "
                                        "Return ONLY the corrected JSON object."},
        ]
        resp2 = self.chat(role, fix, call_tag + "#fix", json_mode=True, temperature=0.0)
        obj2 = parse_json_object(resp2.content)
        if obj2 is None or not all(k in obj2 for k in required_keys):
            raise LLMError(f"{role}: could not obtain valid JSON (keys {required_keys})")
        return obj2, resp2


def parse_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Parse a JSON object, tolerating ```json fences and leading/trailing prose."""
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(t[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def build_client(cfg: dict, cache_path: Path, ledger: Optional[BudgetLedger], tracer: Optional[TraceLogger],
                 mock: bool = False, replay: bool = False) -> LLMClient:
    """Factory used by scripts. ``mock=True`` uses the deterministic offline MockBackend (zero cost)."""
    llm = cfg["llm"]
    if mock:
        from alphagodel.core.mock_llm import MockBackend

        backend: Optional[Backend] = MockBackend()
        model = "mock"
        ledger = None
    elif replay:
        backend, model = None, os.environ.get(llm["model_env"], llm["default_model"])
    else:
        backend = DeepSeekBackend.from_config(cfg)
        model = os.environ.get(llm["model_env"], llm["default_model"])
    return LLMClient(backend, model, cache_path, ledger, tracer, replay=replay,
                     temperature=llm.get("temperature", 0.7), max_tokens=llm.get("max_tokens", 1200))
