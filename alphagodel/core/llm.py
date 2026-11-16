"""LLM client: DeepSeek (OpenAI-compatible) backend, JSON mode, response cache + replay, budget hook.

Cache key = sha256(model, messages, temperature, call_tag). ``call_tag`` encodes the call position
(experiment/generation/round/role/attempt), so a replay is deterministic even when the same prompt is
legitimately asked twice. With ``replay=True`` the client never touches the network: the TA can
reproduce the main results with zero API cost.

Owner: P3. Cache/replay/budget logic implemented; DeepSeekBackend needs a real-key smoke test (W1 D1).
"""
from __future__ import annotations

import ast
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
    latency_s: float = 0.0


class Backend(Protocol):
    def complete(
        self, messages: List[Message], model: str, temperature: float, max_tokens: int,
        json_mode: bool, role: str,
    ) -> Tuple[str, Usage]:
        ...


class DeepSeekBackend:
    """OpenAI-compatible client. Reads key / base URL from env (.env via python-dotenv)."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout_s: int = 60,
        max_retries: int = 4,
        thinking: Optional[str] = None,
    ):
        from openai import OpenAI  # lazy import

        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_s)
        self.max_retries = max_retries
        self.thinking = thinking
        self.last_latency_s: float = 0.0
        self.latencies: List[float] = []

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
        thinking = os.environ.get("DEEPSEEK_THINKING", llm.get("thinking"))
        return cls(key, base, llm.get("timeout_s", 60), llm.get("max_retries", 4), thinking=thinking)

    def complete(self, messages, model, temperature, max_tokens, json_mode, role):
        kwargs: Dict[str, Any] = dict(model=model, messages=messages, temperature=temperature, max_tokens=max_tokens)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if self.thinking in ("disabled", "enabled"):
            kwargs["extra_body"] = {"thinking": {"type": self.thinking}}
        delay = 2.0
        t0 = time.time()
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.client.chat.completions.create(**kwargs)
                lat = time.time() - t0
                self.last_latency_s = lat
                self.latencies.append(lat)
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

    def estimate_worst_cost(self, messages: List[Message], max_tokens: Optional[int] = None) -> float:
        """Dynamically compute worst-case cost before sending LLM request."""
        if not self.ledger:
            return 0.0
        prompt_str = "".join(m.get("content", "") for m in messages)
        prompt_tokens = max(1, len(prompt_str) // 3)
        mt = self.max_tokens if max_tokens is None else max_tokens
        p = self.ledger.prices
        return (prompt_tokens * p.input_cache_miss + mt * p.output) / 1e6

    def chat(
        self, role: str, messages: List[Message], call_tag: str, json_mode: bool = True,
        temperature: Optional[float] = None,
    ) -> LLMResponse:
        temp = self.temperature if temperature is None else temperature
        key = self.cache_key(self.model, messages, temp, call_tag)
        if key in self._cache:
            self.n_cache_hits += 1
            rec = self._cache[key]
            lat = rec.get("latency_s", 0.0)
            return LLMResponse(rec["content"], Usage(**rec["usage"]), rec["model"], True, 0.0, latency_s=lat)
        if self.replay:
            raise CacheMiss(f"replay mode: no cached response for role={role} tag={call_tag}")
        if self.backend is None:
            raise LLMError("no backend configured")
        if self.ledger:
            worst_cost = self.estimate_worst_cost(messages)
            self.ledger.ensure_available(worst_cost)
        t0 = time.time()
        content, usage = self.backend.complete(messages, self.model, temp, self.max_tokens, json_mode, role)
        latency_s = time.time() - t0
        cost = self.ledger.record(role, usage, self.model, {"tag": call_tag}) if self.ledger else 0.0
        self.n_calls += 1
        rec = {"key": key, "role": role, "tag": call_tag, "model": self.model, "content": content,
               "usage": usage.__dict__, "ts": time.time(), "latency_s": latency_s}
        self._cache[key] = rec
        with open(self.cache_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.tracer.log("llm_call", role=role, tag=call_tag, cost_rmb=cost, usage=usage.__dict__, latency_s=latency_s)
        return LLMResponse(content, usage, self.model, False, cost, latency_s=latency_s)

    def chat_json(
        self, role: str, messages: List[Message], call_tag: str, required_keys: Tuple[str, ...] = (),
        temperature: Optional[float] = None,
    ) -> Tuple[Dict[str, Any], LLMResponse]:
        """Chat and parse a JSON object; one repair retry if parsing / required keys fail."""
        # Ensure budget is sufficient for initial call + #fix retry before initiating
        if self.ledger and not self.replay:
            temp = self.temperature if temperature is None else temperature
            key = self.cache_key(self.model, messages, temp, call_tag)
            if key not in self._cache:
                worst1 = self.estimate_worst_cost(messages)
                fix_prompt_len = len("".join(m.get("content", "") for m in messages)) + self.max_tokens * 3 + 200
                fix_tokens = max(1, fix_prompt_len // 3)
                p = self.ledger.prices
                worst_fix = (fix_tokens * p.input_cache_miss + self.max_tokens * p.output) / 1e6
                self.ledger.ensure_available(worst1 + worst_fix)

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
    """Parse a JSON object, tolerating ```json fences anywhere, raw_decode scan, trailing commas, and python dict syntax."""
    if not text or not isinstance(text, str):
        return None

    def _strip_trailing_commas(s: str) -> str:
        return re.sub(r",\s*([\}\]])", r"\1", s)

    # 1. Search for markdown fences containing a JSON object anywhere
    fence_m = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    if fence_m:
        cand = fence_m.group(1).strip()
        for raw in (cand, _strip_trailing_commas(cand)):
            try:
                obj = json.loads(raw, strict=False)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass

    # 2. Try whole text stripped of boundary fences
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip()).strip()
    for raw in (t, _strip_trailing_commas(t)):
        try:
            obj = json.loads(raw, strict=False)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    # 3. Scanning with json.JSONDecoder(strict=False).raw_decode from every '{'
    decoder = json.JSONDecoder(strict=False)
    for target in (text, _strip_trailing_commas(text)):
        idx = 0
        while True:
            pos = target.find("{", idx)
            if pos == -1:
                break
            try:
                obj, _ = decoder.raw_decode(target, idx=pos)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
            idx = pos + 1

    # 4. Fallback to outermost { ... } with ast.literal_eval for python dicts
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        snippet = text[start : end + 1]
        for s in (_strip_trailing_commas(snippet), snippet):
            try:
                obj = json.loads(s, strict=False)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
            try:
                obj = ast.literal_eval(s)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass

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
