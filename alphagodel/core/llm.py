"""LLM client: DeepSeek (OpenAI-compatible) backend, JSON mode, response cache + replay, budget hook.

Cache key (v2) = sha256(v="v2", model, messages, temperature, max_tokens, json_mode, thinking, call_tag).
``call_tag`` encodes the call position (experiment/generation/round/role/attempt), so a replay is
deterministic even when the same prompt is legitimately asked twice. Legacy pre-T02R v1 caches are
isolated behind ``legacy_cache_protocol=True`` so current requests never accidentally match stale settings.

Budget safety:
- Conservative input token upper bound = UTF-8 byte count + per-message & protocol framing overhead.
- Hidden SDK retries are disabled (``OpenAI(..., max_retries=0)``); retries are budgeted per attempt.
- Atomic pre-call reservation -> post-call settlement; uncertain-billing errors retain conservative spend.

Owner: P3 (repaired in T02R).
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

CACHE_KEY_VERSION = "v2"
PER_MESSAGE_OVERHEAD_TOKENS = 16
REQUEST_BASE_OVERHEAD_TOKENS = 32
JSON_MODE_OVERHEAD_TOKENS = 32


class CacheMiss(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


class UnbilledLLMError(LLMError):
    """Raised ONLY when a failure provably occurred before any remote token generation/billing."""


class LLMTransportError(LLMError):
    """Backend delivery failed after its budget-aware retry policy."""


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


def estimate_prompt_tokens_upper_bound(messages: List[Message], json_mode: bool = True) -> int:
    """Auditable conservative upper bound on prompt tokens for byte-level BPE tokenizers.

    Every Unicode string encodes into ``B`` UTF-8 bytes; byte-level BPE starts from single-byte base
    tokens and merges pairs, so content token count is strictly ``<= B``. Protocol framing adds fixed
    per-message and request/JSON-mode safety margins.
    """
    msg_bytes = 0
    for m in messages:
        role_b = len(str(m.get("role", "")).encode("utf-8"))
        content_b = len(str(m.get("content", "")).encode("utf-8"))
        msg_bytes += role_b + content_b + PER_MESSAGE_OVERHEAD_TOKENS
    overhead = REQUEST_BASE_OVERHEAD_TOKENS + (JSON_MODE_OVERHEAD_TOKENS if json_mode else 0)
    return max(1, msg_bytes + overhead)


class DeepSeekBackend:
    """OpenAI-compatible client with SDK retries disabled so LLMClient controls budgeted retries."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout_s: int = 60,
        max_retries: int = 0,
        thinking: Optional[str] = None,
    ):
        from openai import OpenAI  # lazy import

        # Disable internal OpenAI SDK retries so every network attempt is explicitly budgeted by LLMClient
        self.client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_s, max_retries=0)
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
            raise UnbilledLLMError(f"missing env var {llm['api_key_env']} (copy .env.example to .env)")
        base = os.environ.get(llm["base_url_env"], "https://api.deepseek.com")
        thinking = os.environ.get("DEEPSEEK_THINKING", llm.get("thinking"))
        # Single attempt per backend.complete(); transport retries are owned by LLMClient
        return cls(key, base, llm.get("timeout_s", 60), max_retries=0, thinking=thinking)

    def complete(self, messages, model, temperature, max_tokens, json_mode, role):
        kwargs: Dict[str, Any] = dict(model=model, messages=messages, temperature=temperature, max_tokens=max_tokens)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if self.thinking in ("disabled", "enabled"):
            kwargs["extra_body"] = {"thinking": {"type": self.thinking}}
        t0 = time.time()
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
            usage = Usage(int(u.prompt_tokens), int(cached or 0), int(u.completion_tokens))
            return resp.choices[0].message.content or "", usage
        except UnbilledLLMError:
            raise
        except Exception as e:
            status = getattr(e, "status_code", None)
            if status in (400, 401, 403, 404, 422, 429):
                raise UnbilledLLMError(f"DeepSeek unbilled HTTP status {status}") from None
            raise LLMError(f"DeepSeek call failed (billing uncertain): {type(e).__name__}, HTTP status {status}") from None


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
        thinking: Optional[str] = None,
        max_retries: int = 0,
        retry_backoff_s: float = 2.0,
        legacy_cache_protocol: bool = False,
        role_max_tokens: Optional[Dict[str, int]] = None,
    ):
        self.backend = backend
        self.model = model
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger = ledger
        self.tracer = tracer or NullTracer()
        self.replay = replay
        self.temperature = temperature
        self.max_tokens = int(max_tokens)
        self.role_max_tokens: Dict[str, int] = {str(k): int(v) for k, v in (role_max_tokens or {}).items()}
        self.est_cost_per_call = est_cost_per_call
        self.thinking = thinking if thinking is not None else getattr(backend, "thinking", None)
        self.max_retries = max(0, int(max_retries))
        self.retry_backoff_s = float(retry_backoff_s)
        self.legacy_cache_protocol = bool(legacy_cache_protocol)
        self.n_calls = 0           # real (non-cached) backend calls
        self.n_cache_hits = 0
        self._cache_v2: Dict[str, Dict[str, Any]] = {}
        self._cache_legacy_v1: Dict[str, Dict[str, Any]] = {}
        if self.cache_path.exists():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    if rec.get("key_version") == CACHE_KEY_VERSION:
                        self._cache_v2[rec["key"]] = rec
                    else:
                        self._cache_legacy_v1[rec["key"]] = rec

    @property
    def _cache(self) -> Dict[str, Dict[str, Any]]:
        """Read-only view for backward inspection."""
        if self.legacy_cache_protocol:
            return {**self._cache_legacy_v1, **self._cache_v2}
        return self._cache_v2

    # ------------------------------------------------------------------ cache keys & cost bounds
    @staticmethod
    def cache_key(
        model: str,
        messages: List[Message],
        temperature: float,
        call_tag: str,
        max_tokens: int = 1200,
        json_mode: bool = True,
        thinking: Optional[str] = None,
    ) -> str:
        blob = json.dumps(
            {
                "v": CACHE_KEY_VERSION,
                "m": model,
                "msg": messages,
                "t": float(temperature),
                "max_tokens": int(max_tokens),
                "json_mode": bool(json_mode),
                "thinking": thinking or "default",
                "tag": call_tag,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    @staticmethod
    def legacy_v1_cache_key(model: str, messages: List[Message], temperature: float, call_tag: str) -> str:
        """Explicit pre-T02R cache key digest (used ONLY when ``legacy_cache_protocol=True``)."""
        blob = json.dumps(
            {"m": model, "msg": messages, "t": temperature, "tag": call_tag},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def max_tokens_for(self, role: str) -> int:
        """Resolve effective max_tokens for ``role`` (falls back to global ``self.max_tokens``)."""
        return int(self.role_max_tokens.get(role, self.max_tokens))

    def _lookup_cache(
        self,
        messages: List[Message],
        temp: float,
        call_tag: str,
        json_mode: bool,
        max_tokens: Optional[int] = None,
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        mt = self.max_tokens if max_tokens is None else int(max_tokens)
        v2_key = self.cache_key(
            self.model,
            messages,
            temp,
            call_tag,
            max_tokens=mt,
            json_mode=json_mode,
            thinking=self.thinking,
        )
        if v2_key in self._cache_v2:
            return v2_key, self._cache_v2[v2_key]
        if self.legacy_cache_protocol:
            v1_key = self.legacy_v1_cache_key(self.model, messages, temp, call_tag)
            if v1_key in self._cache_legacy_v1:
                return v1_key, self._cache_legacy_v1[v1_key]
        return v2_key, None

    def estimate_worst_cost(
        self,
        messages: List[Message],
        max_tokens: Optional[int] = None,
        json_mode: bool = True,
    ) -> float:
        """Compute conservative upper-bound RMB cost before sending an LLM request."""
        if not self.ledger:
            return 0.0
        prompt_tokens_ub = estimate_prompt_tokens_upper_bound(messages, json_mode=json_mode)
        mt = self.max_tokens if max_tokens is None else int(max_tokens)
        p = self.ledger.prices
        return (prompt_tokens_ub * p.input_cache_miss + max(0, mt) * p.output) / 1e6

    def estimate_fix_retry_worst_cost(
        self,
        messages: List[Message],
        required_keys: Tuple[str, ...] = (),
        max_tokens: Optional[int] = None,
    ) -> float:
        """Conservative upper-bound RMB cost for a potential ``#fix`` JSON repair call."""
        if not self.ledger:
            return 0.0
        mt = self.max_tokens if max_tokens is None else int(max_tokens)
        base_prompt_ub = estimate_prompt_tokens_upper_bound(messages, json_mode=True)
        fix_instr = (
            f"Your reply was not a valid JSON object with keys {list(required_keys)}. "
            "Return ONLY the corrected JSON object."
        )
        # Bound echoed assistant output (up to 3 UTF-8 bytes per output token) + two framing messages
        echoed_assistant_ub = mt * 3 + PER_MESSAGE_OVERHEAD_TOKENS + 16
        fix_user_ub = len(fix_instr.encode("utf-8")) + PER_MESSAGE_OVERHEAD_TOKENS + 8
        total_fix_prompt_ub = base_prompt_ub + echoed_assistant_ub + fix_user_ub
        p = self.ledger.prices
        return (total_fix_prompt_ub * p.input_cache_miss + mt * p.output) / 1e6

    # ------------------------------------------------------------------ core execution
    def _write_cache_record(
        self,
        key: str,
        role: str,
        call_tag: str,
        content: str,
        usage: Usage,
        latency_s: float,
        temp: float,
        json_mode: bool,
        max_tokens: Optional[int] = None,
    ) -> None:
        mt = self.max_tokens if max_tokens is None else int(max_tokens)
        rec = {
            "key": key,
            "key_version": CACHE_KEY_VERSION,
            "role": role,
            "tag": call_tag,
            "model": self.model,
            "request_cfg": {
                "temperature": float(temp),
                "max_tokens": mt,
                "json_mode": bool(json_mode),
                "thinking": self.thinking or "default",
            },
            "content": content,
            "usage": usage.__dict__,
            "ts": time.time(),
            "latency_s": latency_s,
        }
        self._cache_v2[key] = rec
        with open(self.cache_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _invoke_with_budget(
        self,
        role: str,
        messages: List[Message],
        call_tag: str,
        json_mode: bool,
        temp: float,
        pre_reserved_id: Optional[str] = None,
        defer_settle: bool = False,
        max_tokens: Optional[int] = None,
    ) -> Tuple[str, Usage, float, float, Optional[str]]:
        """Execute backend call(s) under unified retry and atomic budget reservation contract."""
        if self.backend is None:
            if pre_reserved_id and self.ledger:
                self.ledger.release(pre_reserved_id)
            raise LLMError("no backend configured")

        mt = self.max_tokens_for(role) if max_tokens is None else int(max_tokens)
        worst_cost = self.estimate_worst_cost(messages, max_tokens=mt, json_mode=json_mode)
        res_id = pre_reserved_id
        delay = self.retry_backoff_s

        for attempt in range(self.max_retries + 1):
            if self.ledger and res_id is None:
                res_id = self.ledger.reserve(worst_cost, role=role, meta={"tag": call_tag, "attempt": attempt})
            t0 = time.time()
            try:
                content, usage = self.backend.complete(
                    messages, self.model, temp, mt, json_mode, role
                )
                latency_s = time.time() - t0
                self.n_calls += 1
                if self.ledger:
                    if defer_settle:
                        return content, usage, 0.0, latency_s, res_id
                    cost, _ = self.ledger.settle(
                        res_id or "", role, usage, self.model, meta={"tag": call_tag, "attempt": attempt}
                    )
                    res_id = None
                else:
                    cost = 0.0
                return content, usage, cost, latency_s, None
            except UnbilledLLMError as e:
                if self.ledger and res_id is not None:
                    self.ledger.release(res_id)
                    res_id = None
                if attempt >= self.max_retries:
                    raise LLMTransportError(f"LLM call failed (unbilled) after {attempt + 1} attempt(s): {e}") from e
                if delay > 0:
                    time.sleep(delay)
                    delay *= 2.0
            except Exception as e:
                if self.ledger and res_id is not None:
                    self.ledger.retain_uncertain(
                        res_id,
                        role=role,
                        model=self.model,
                        error=str(e),
                        meta={"tag": call_tag, "attempt": attempt},
                    )
                    res_id = None
                if attempt >= self.max_retries:
                    raise LLMTransportError(f"LLM call failed (uncertain billing retained): {e}") from e
                if delay > 0:
                    time.sleep(delay)
                    delay *= 2.0

        raise LLMError("unreachable")

    def chat(
        self,
        role: str,
        messages: List[Message],
        call_tag: str,
        json_mode: bool = True,
        temperature: Optional[float] = None,
        _pre_reserved_id: Optional[str] = None,
        max_tokens: Optional[int] = None,
    ) -> LLMResponse:
        temp = self.temperature if temperature is None else temperature
        mt = self.max_tokens_for(role) if max_tokens is None else int(max_tokens)
        key, cached_rec = self._lookup_cache(messages, temp, call_tag, json_mode, max_tokens=mt)
        if cached_rec is not None:
            if _pre_reserved_id and self.ledger:
                self.ledger.release(_pre_reserved_id)
            self.n_cache_hits += 1
            lat = cached_rec.get("latency_s", 0.0)
            return LLMResponse(
                cached_rec["content"],
                Usage(**cached_rec["usage"]),
                cached_rec["model"],
                True,
                0.0,
                latency_s=lat,
            )
        if self.replay:
            if _pre_reserved_id and self.ledger:
                self.ledger.release(_pre_reserved_id)
            raise CacheMiss(
                f"replay mode: no cached response for role={role} tag={call_tag} "
                f"(model={self.model}, temp={temp}, max_tokens={mt}, "
                f"thinking={self.thinking or 'default'}, json_mode={json_mode}, "
                f"legacy_v1={self.legacy_cache_protocol})"
            )

        content, usage, cost, latency_s, _ = self._invoke_with_budget(
            role,
            messages,
            call_tag,
            json_mode=json_mode,
            temp=temp,
            pre_reserved_id=_pre_reserved_id,
            defer_settle=False,
            max_tokens=mt,
        )
        self._write_cache_record(key, role, call_tag, content, usage, latency_s, temp, json_mode, max_tokens=mt)
        self.tracer.log(
            "llm_call", role=role, tag=call_tag, cost_rmb=cost, usage=usage.__dict__, latency_s=latency_s
        )
        return LLMResponse(content, usage, self.model, False, cost, latency_s=latency_s)

    def chat_json(
        self,
        role: str,
        messages: List[Message],
        call_tag: str,
        required_keys: Tuple[str, ...] = (),
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Tuple[Dict[str, Any], LLMResponse]:
        """Chat and parse a JSON object; one repair retry if parsing / required keys fail."""
        temp = self.temperature if temperature is None else temperature
        mt = self.max_tokens_for(role) if max_tokens is None else int(max_tokens)
        key1, cached1 = self._lookup_cache(messages, temp, call_tag, json_mode=True, max_tokens=mt)

        if cached1 is not None or self.replay or not self.ledger:
            resp = self.chat(role, messages, call_tag, json_mode=True, temperature=temp, max_tokens=mt)
            obj = parse_json_object(resp.content)
            if obj is not None and all(k in obj for k in required_keys):
                return obj, resp
            fix = messages + [
                {"role": "assistant", "content": resp.content},
                {
                    "role": "user",
                    "content": (
                        f"Your reply was not a valid JSON object with keys {list(required_keys)}. "
                        "Return ONLY the corrected JSON object."
                    ),
                },
            ]
            resp2 = self.chat(role, fix, call_tag + "#fix", json_mode=True, temperature=0.0, max_tokens=mt)
            obj2 = parse_json_object(resp2.content)
            if obj2 is None or not all(k in obj2 for k in required_keys):
                raise LLMError(f"{role}: could not obtain valid JSON (keys {required_keys})")
            return obj2, resp2

        # Live budgeted call: atomically reserve BOTH initial call + worst-case #fix retry up front
        worst1 = self.estimate_worst_cost(messages, max_tokens=mt, json_mode=True)
        worst_fix = self.estimate_fix_retry_worst_cost(messages, required_keys=required_keys, max_tokens=mt)
        res_id = self.ledger.reserve(worst1 + worst_fix, role=role, meta={"tag": call_tag, "phase": "chat_json"})

        content1, usage1, _, lat1, active_res = self._invoke_with_budget(
            role,
            messages,
            call_tag,
            json_mode=True,
            temp=temp,
            pre_reserved_id=res_id,
            defer_settle=True,
            max_tokens=mt,
        )
        self._write_cache_record(key1, role, call_tag, content1, usage1, lat1, temp, json_mode=True, max_tokens=mt)
        obj = parse_json_object(content1)
        if obj is not None and all(k in obj for k in required_keys):
            cost1, _ = self.ledger.settle(active_res or "", role, usage1, self.model, meta={"tag": call_tag})
            self.tracer.log(
                "llm_call", role=role, tag=call_tag, cost_rmb=cost1, usage=usage1.__dict__, latency_s=lat1
            )
            return obj, LLMResponse(content1, usage1, self.model, False, cost1, latency_s=lat1)

        # JSON parse / schema failed -> settle call 1 AND atomically reserve exact #fix worst-case under one lock
        fix = messages + [
            {"role": "assistant", "content": content1},
            {
                "role": "user",
                "content": (
                    f"Your reply was not a valid JSON object with keys {list(required_keys)}. "
                    "Return ONLY the corrected JSON object."
                ),
            },
        ]
        fix_tag = call_tag + "#fix"
        _, cached_fix = self._lookup_cache(fix, 0.0, fix_tag, json_mode=True, max_tokens=mt)
        next_est = None if cached_fix is not None else self.estimate_worst_cost(fix, max_tokens=mt, json_mode=True)
        cost1, fix_res_id = self.ledger.settle(
            active_res or "",
            role,
            usage1,
            self.model,
            meta={"tag": call_tag},
            next_reserve_rmb=next_est,
            next_role=role,
            next_meta={"tag": fix_tag},
        )
        self.tracer.log("llm_call", role=role, tag=call_tag, cost_rmb=cost1, usage=usage1.__dict__, latency_s=lat1)
        resp2 = self.chat(
            role, fix, fix_tag, json_mode=True, temperature=0.0, _pre_reserved_id=fix_res_id, max_tokens=mt
        )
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


def build_client(
    cfg: dict,
    cache_path: Path,
    ledger: Optional[BudgetLedger],
    tracer: Optional[TraceLogger],
    mock: bool = False,
    replay: bool = False,
    legacy_cache_protocol: bool = False,
) -> LLMClient:
    """Factory used by scripts. ``mock=True`` uses the deterministic offline MockBackend (zero cost)."""
    llm = cfg["llm"]
    thinking = os.environ.get("DEEPSEEK_THINKING", llm.get("thinking"))
    if mock:
        from alphagodel.core.mock_llm import MockBackend

        backend: Optional[Backend] = MockBackend()
        model = "mock"
        ledger = None
        thinking = "mock"
        max_retries = 0
    elif replay:
        backend = None
        model = os.environ.get(llm["model_env"], llm["default_model"])
        max_retries = 0
    else:
        backend = DeepSeekBackend.from_config(cfg)
        model = os.environ.get(llm["model_env"], llm["default_model"])
        max_retries = int(llm.get("max_retries", 4))
    return LLMClient(
        backend,
        model,
        cache_path,
        ledger,
        tracer,
        replay=replay,
        temperature=llm.get("temperature", 0.7),
        max_tokens=llm.get("max_tokens", 1200),
        thinking=thinking,
        max_retries=max_retries,
        legacy_cache_protocol=legacy_cache_protocol,
        role_max_tokens=llm.get("role_max_tokens"),
    )
