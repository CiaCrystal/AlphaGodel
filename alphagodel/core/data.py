"""Data access with segment-level permissions, verified dataset snapshots, and unified DataIdentity.

Access levels
-------------
INNER : factor_train, factor_valid                 (inner agents, tools, evaluator)
GATE  : + meta_valid                               (significance gate / MetaScorer only)
FINAL : + final_test (+ test_a / test_b)           (scripts/05_final_test.py only, once)

Identity & Cache Guarantees (T03R / v4)
---------------------------------------
- Calendar hash alone is NEVER treated as a dataset snapshot. ``compute_dataset_snapshot`` hashes
  calendars, constituent tables, and market/benchmark feature binaries, and verifies against
  ``qlib_manifest.json`` when present (failing closed via ``DataIdentityError`` on missing or tampered data).
- ``DataIdentity``, ``SegmentIdentity``, and ``PreprocessIdentity`` provide a single immutable contract
  consumed by ``DataAccess``, ``Evaluator``, and ``ToolContext``.
- ``init_qlib`` tracks active ``(provider_uri, content_digest, kernels)`` and either rejects conflicting
  providers pre-read (when ``allow_provider_switch=False``) or clears Qlib's memory cache ``H`` and
  re-initializes Qlib before reading.

Owner: P2 (repaired in T03R).
"""
from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from alphagodel.config import resolve_path

SEGMENT_ORDER = ("factor_train", "factor_valid", "meta_valid", "final_test")
CACHE_SCHEMA_VERSION = "v4"


class AccessLevel(str, Enum):
    INNER = "inner"
    GATE = "gate"
    FINAL = "final"


ALLOWED: Dict[AccessLevel, Tuple[str, ...]] = {
    AccessLevel.INNER: ("factor_train", "factor_valid"),
    AccessLevel.GATE: ("factor_train", "factor_valid", "meta_valid"),
    AccessLevel.FINAL: ("factor_train", "factor_valid", "meta_valid", "final_test", "test_a", "test_b"),
}


class SegmentPermissionError(PermissionError):
    pass


class DataIdentityError(RuntimeError):
    """Raised when a Qlib dataset lacks verifiable snapshot identity or fails manifest verification."""


class ProviderConflictError(RuntimeError):
    """Raised when a DataAccess requests a different Qlib provider while provider switching is locked."""


@dataclass(frozen=True)
class PreprocessIdentity:
    """Immutable cross-sectional preprocessing contract shared by Evaluator and ToolContext."""
    winsorize: str = "mad"
    mad_k: float = 5.0
    zscore: bool = True

    @classmethod
    def from_config(cls, cfg: dict) -> "PreprocessIdentity":
        ev = cfg.get("evaluator", {})
        win = str(ev.get("winsorize", "mad"))
        mad_k = float(ev.get("mad_k", 5.0)) if win == "mad" else 0.0
        return cls(winsorize=win, mad_k=mad_k, zscore=bool(ev.get("zscore", True)))


@dataclass(frozen=True)
class SegmentIdentity:
    """Complete immutable identity for a single resolved segment under a verified Qlib provider."""
    schema_version: str
    provider_uri: str
    snapshot_tag: str
    content_digest: str
    calendar_digest: str
    constituents_digest: str
    market: str
    benchmark: str
    segment: str
    start: str
    end: str
    embargo_days: int
    buffer_end: str
    label_spec: str

    def token(self) -> str:
        blob = json.dumps(dataclasses.asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True)
class DataIdentity:
    """Complete immutable dataset & split identity exposed by core.data."""
    schema_version: str
    provider_uri: str
    snapshot_tag: str
    content_digest: str
    calendar_digest: str
    constituents_digest: str
    market: str
    benchmark: str
    embargo_days: int
    label_spec: str
    visible_segments: Tuple[Tuple[str, str, str, str], ...]  # (name, start, end, buffer_end)

    def to_dict(self) -> Dict[str, Any]:
        d = dataclasses.asdict(self)
        d["visible_segments"] = [
            {"segment": s, "start": st, "end": en, "buffer_end": buf}
            for s, st, en, buf in self.visible_segments
        ]
        return d

    def token(self) -> str:
        blob = json.dumps(dataclasses.asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def apply_embargo(segments: Dict[str, Sequence[str]], calendar: Sequence[str], n: int) -> Dict[str, Tuple[str, str]]:
    """Shift the start of every segment except the first by ``n`` trading days.

    ``calendar`` is a sorted list of ISO dates (str). Returns {name: (start, end)} as ISO strings.
    """
    cal = [str(d)[:10] for d in calendar]
    out: Dict[str, Tuple[str, str]] = {}
    for i, name in enumerate(SEGMENT_ORDER):
        if name not in segments:
            continue
        start, end = str(segments[name][0]), str(segments[name][1])
        if i > 0 and n > 0:
            idx = next((j for j, d in enumerate(cal) if d >= start), None)
            if idx is not None and idx + n < len(cal):
                start = cal[idx + n]
        out[name] = (start, end)
    return out


def check_no_overlap(segs: Dict[str, Tuple[str, str]]) -> None:
    ordered = [segs[n] for n in SEGMENT_ORDER if n in segs]
    for (s1, e1), (s2, e2) in zip(ordered, ordered[1:]):
        if not e1 < s2:
            raise ValueError(f"segments overlap or touch: {e1} >= {s2}")


# ------------------------------------------------------------------ dataset snapshot & manifest
_SNAPSHOT_MEMO: Dict[Tuple[str, str, str, str], Tuple[str, str, str, str]] = {}
_DIRECT_HASH_MAX_INSTRUMENTS = 250


def _find_instrument_file(inst_dir: Path, market: str) -> Path:
    exact = inst_dir / f"{market}.txt"
    if exact.is_file():
        return exact
    target = f"{market.lower()}.txt"
    for p in sorted(inst_dir.glob("*.txt")):
        if p.name.lower() == target:
            return p
    raise DataIdentityError(f"Constituent file '{market}.txt' not found in {inst_dir}")


def _find_feature_dir(features_root: Path, inst_code: str) -> Optional[Path]:
    low = features_root / inst_code.lower()
    if low.is_dir():
        return low
    up = features_root / inst_code.upper()
    if up.is_dir():
        return up
    return None


def _hash_universe_features(features_root: Path, inst_codes: Sequence[str]) -> Tuple[str, int, int]:
    h = hashlib.sha256()
    n_files = 0
    n_bytes = 0
    for code in sorted({c.lower() for c in inst_codes}):
        d = _find_feature_dir(features_root, code)
        if d is None:
            continue
        for bf in sorted(d.glob("*.bin")):
            if not bf.is_file():
                continue
            raw = bf.read_bytes()
            h.update(code.encode("utf-8"))
            h.update(b"/")
            h.update(bf.name.encode("utf-8"))
            h.update(b"\0")
            h.update(raw)
            n_files += 1
            n_bytes += len(raw)
    if n_files == 0:
        raise DataIdentityError(
            f"No binary feature files (*.bin) found under {features_root} for {len(inst_codes)} instruments"
        )
    return h.hexdigest(), n_files, n_bytes


def _stat_signature(cal_files: Sequence[Path], inst_files: Sequence[Path], features_root: Path, inst_codes: Sequence[str]) -> str:
    sh = hashlib.sha256()
    for p in list(cal_files) + list(inst_files):
        st = p.stat()
        sh.update(f"T:{p.name}:{st.st_size}:{st.st_mtime_ns}:{st.st_ino}\n".encode("utf-8"))
    for code in sorted({c.lower() for c in inst_codes}):
        d = _find_feature_dir(features_root, code)
        if d is None:
            sh.update(f"M:{code}\n".encode("utf-8"))
            continue
        for bf in sorted(d.glob("*.bin")):
            st = bf.stat()
            sh.update(f"B:{code}/{bf.name}:{st.st_size}:{st.st_mtime_ns}:{st.st_ino}\n".encode("utf-8"))
    return sh.hexdigest()


def build_qlib_manifest(provider_dir: Path, markets: Sequence[str] = ("csi300", "csi500"), benchmarks: Sequence[str] = ("SH000300", "SH000905")) -> Dict[str, Any]:
    """Build a verifiable cryptographic manifest covering calendars, constituent tables, and feature binaries."""
    root = provider_dir.resolve()
    cal_dir = root / "calendars"
    inst_dir = root / "instruments"
    feat_dir = root / "features"
    if not (cal_dir / "day.txt").is_file() or not inst_dir.is_dir() or not feat_dir.is_dir():
        raise DataIdentityError(f"Invalid Qlib dataset structure at {root}")

    calendars = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(cal_dir.glob("*.txt")) if p.is_file()}
    instruments = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(inst_dir.glob("*.txt")) if p.is_file()}

    market_entries: Dict[str, Any] = {}
    for mkt in markets:
        mf = _find_instrument_file(inst_dir, mkt)
        codes = {ln.split()[0].lower() for ln in mf.read_text(encoding="utf-8").splitlines() if ln.strip()}
        for bm in benchmarks:
            if _find_feature_dir(feat_dir, bm) is not None:
                codes.add(bm.lower())
        f_sha, n_files, n_bytes = _hash_universe_features(feat_dir, sorted(codes))
        market_entries[mkt.lower()] = {
            "instrument_file": mf.name,
            "instrument_sha256": instruments[mf.name],
            "unique_instruments_with_benchmarks": len(codes),
            "feature_files": n_files,
            "feature_bytes": n_bytes,
            "features_sha256": f_sha,
        }

    overall_blob = json.dumps(
        {"calendars": calendars, "instruments": instruments, "markets": market_entries},
        sort_keys=True,
    )
    overall_sha = hashlib.sha256(overall_blob.encode("utf-8")).hexdigest()
    return {
        "schema_version": "qlib_manifest_v1",
        "calendar_day_sha256_16": calendars["day.txt"][:16],
        "dataset_snapshot_sha256": overall_sha,
        "dataset_snapshot_id": overall_sha[:24],
        "calendars": calendars,
        "instruments": instruments,
        "markets": market_entries,
    }


def _resolve_manifest_path(cfg: dict, provider_root: Path) -> Optional[Path]:
    dcfg = cfg.get("data", {})
    explicit = dcfg.get("data_manifest_path")
    if explicit:
        p = resolve_path(str(explicit))
        if not p.is_file():
            raise DataIdentityError(f"Configured data_manifest_path does not exist: {p}")
        return p
    in_provider = provider_root / "qlib_manifest.json"
    if in_provider.is_file():
        return in_provider
    default_cn = resolve_path("data/qlib_data/cn_data").resolve()
    default_manifest = resolve_path("data/qlib_manifest.json")
    if provider_root == default_cn and default_manifest.is_file():
        return default_manifest
    return None


def compute_dataset_snapshot(
    provider_dir: Path,
    market: str,
    benchmark: str = "SH000300",
    manifest_path: Optional[Path] = None,
) -> Tuple[str, str, str]:
    """Return ``(content_digest_24, calendar_digest_16, constituents_digest_16)`` or raise ``DataIdentityError``."""
    if not provider_dir.exists() or not provider_dir.is_dir():
        raise DataIdentityError(f"Qlib provider directory does not exist: {provider_dir}")
    root = provider_dir.resolve()
    cal_dir = root / "calendars"
    day_file = cal_dir / "day.txt"
    inst_dir = root / "instruments"
    feat_dir = root / "features"
    if not day_file.is_file():
        raise DataIdentityError(f"Missing Qlib calendar file: {day_file}")
    if not inst_dir.is_dir():
        raise DataIdentityError(f"Missing Qlib instruments directory: {inst_dir}")
    if not feat_dir.is_dir():
        raise DataIdentityError(f"Missing Qlib features directory: {feat_dir}")

    cal_files = sorted(p for p in cal_dir.glob("*.txt") if p.is_file())
    inst_files = sorted(p for p in inst_dir.glob("*.txt") if p.is_file())
    mkt_file = _find_instrument_file(inst_dir, market)
    codes = {ln.split()[0].lower() for ln in mkt_file.read_text(encoding="utf-8").splitlines() if ln.strip()}
    if not codes:
        raise DataIdentityError(f"Constituent file {mkt_file} contains 0 instruments")
    for bm in {benchmark, "SH000300", "SH000905"}:
        if bm and _find_feature_dir(feat_dir, bm) is not None:
            codes.add(bm.lower())

    use_stat_memo = len(codes) > _DIRECT_HASH_MAX_INSTRUMENTS
    memo_key: Optional[Tuple[str, str, str, str]] = None
    if use_stat_memo:
        sig = _stat_signature(cal_files, inst_files, feat_dir, sorted(codes))
        memo_key = (str(root), market.lower(), benchmark.lower(), sig)

    if memo_key is not None and memo_key in _SNAPSHOT_MEMO:
        content_digest, cal_digest, const_digest, feat_sha = _SNAPSHOT_MEMO[memo_key]
    else:
        cal_sha_map = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in cal_files}
        inst_sha_map = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inst_files}
        feat_sha, _, _ = _hash_universe_features(feat_dir, sorted(codes))
        cal_digest = cal_sha_map["day.txt"][:16]
        const_digest = inst_sha_map[mkt_file.name][:16]
        combo = json.dumps(
            {
                "cal": cal_sha_map,
                "inst": inst_sha_map,
                "mkt": market.lower(),
                "bench": benchmark.lower(),
                "feat": feat_sha,
            },
            sort_keys=True,
        )
        content_digest = hashlib.sha256(combo.encode("utf-8")).hexdigest()[:24]
        if memo_key is not None:
            _SNAPSHOT_MEMO[memo_key] = (content_digest, cal_digest, const_digest, feat_sha)

    # Verify against manifest if present (pre-read tamper rejection)
    if manifest_path is not None and manifest_path.is_file():
        try:
            man = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as e:
            raise DataIdentityError(f"Corrupt qlib manifest at {manifest_path}: {e}") from e
        exp_cals = man.get("calendars", {})
        if "day.txt" in exp_cals and exp_cals["day.txt"][:16] != cal_digest:
            raise DataIdentityError(
                f"Calendar digest mismatch vs manifest {manifest_path}: actual={cal_digest} expected={exp_cals['day.txt'][:16]}"
            )
        exp_insts = man.get("instruments", {})
        if mkt_file.name in exp_insts and exp_insts[mkt_file.name][:16] != const_digest:
            raise DataIdentityError(
                f"Constituent digest mismatch for {mkt_file.name} vs manifest {manifest_path}: "
                f"actual={const_digest} expected={exp_insts[mkt_file.name][:16]}"
            )
        mkt_man = man.get("markets", {}).get(market.lower())
        if mkt_man and "features_sha256" in mkt_man and benchmark.upper() in ("SH000300", "SH000905"):
            if feat_sha != mkt_man["features_sha256"]:
                raise DataIdentityError(
                    f"Feature binary digest mismatch for market={market} vs manifest {manifest_path}"
                )

    return content_digest, cal_digest, const_digest


# ------------------------------------------------------------------ Qlib global state
_ACTIVE_QLIB_STATE: Optional[Tuple[str, str, int]] = None


def active_qlib_provider() -> Optional[str]:
    return _ACTIVE_QLIB_STATE[0] if _ACTIVE_QLIB_STATE is not None else None


def init_qlib(cfg: dict, verified_digest: Optional[str] = None) -> None:
    """Initialise or safely switch Qlib to match ``cfg['data']``, preventing stale global provider reads."""
    global _ACTIVE_QLIB_STATE
    dcfg = cfg.get("data", {})
    provider_path = resolve_path(dcfg["provider_uri"]).resolve()
    canonical_uri = str(provider_path)
    market = str(dcfg.get("market", "csi300"))
    benchmark = str(dcfg.get("benchmark", "SH000300"))
    if verified_digest is not None:
        content_digest = verified_digest
    else:
        man_path = _resolve_manifest_path(cfg, provider_path)
        content_digest, _, _ = compute_dataset_snapshot(provider_path, market, benchmark, manifest_path=man_path)
    kernels = int(dcfg.get("kernels", 1))
    desired_state = (canonical_uri, content_digest, kernels)

    if _ACTIVE_QLIB_STATE == desired_state:
        return

    if _ACTIVE_QLIB_STATE is not None and _ACTIVE_QLIB_STATE[0] != canonical_uri:
        allow_switch = bool(dcfg.get("allow_provider_switch", True))
        if not allow_switch:
            raise ProviderConflictError(
                f"Qlib global provider conflict: active={_ACTIVE_QLIB_STATE[0]!r}, requested={canonical_uri!r} "
                f"(set data.allow_provider_switch=True or run in a separate process)"
            )

    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    import qlib
    from qlib.constant import REG_CN
    from qlib.data.cache import H

    if _ACTIVE_QLIB_STATE is not None:
        H.clear()

    mlruns = resolve_path(cfg.get("project", {}).get("runs_dir", "runs")) / "_mlruns"
    mlruns.mkdir(parents=True, exist_ok=True)
    exp_manager = {
        "class": "MLflowExpManager",
        "module_path": "qlib.workflow.expm",
        "kwargs": {"uri": str(mlruns), "default_exp_name": "AlphaGodel"},
    }
    qlib.init(
        provider_uri=canonical_uri,
        region=REG_CN,
        kernels=kernels,
        exp_manager=exp_manager,
    )
    _ACTIVE_QLIB_STATE = desired_state


@contextlib.contextmanager
def _causal_qlib_query():
    """Clamp Qlib's right-window extension so raw features past ``end_time`` are never read."""
    from qlib.data.data import Cal, LocalExpressionProvider
    from qlib.utils import time_to_slc_point

    orig = LocalExpressionProvider.expression

    def _clamped_expression(self, instrument, field, start_time=None, end_time=None, freq="day"):
        if not self.time2idx:
            return orig(self, instrument, field, start_time=start_time, end_time=end_time, freq="day")
        expression = self.get_expression_instance(field)
        st = time_to_slc_point(start_time)
        et = time_to_slc_point(end_time)
        _, _, start_index, end_index = Cal.locate_index(st, et, freq=freq, future=False)
        lft_etd, _ = expression.get_extended_window_size()
        query_start, query_end = max(0, start_index - lft_etd), end_index
        series = expression.load(instrument, query_start, query_end, freq)
        try:
            series = series.astype("float32")
        except (ValueError, TypeError):
            pass
        if not series.empty:
            series = series.loc[start_index:end_index]
        return series

    LocalExpressionProvider.expression = _clamped_expression
    try:
        yield
    finally:
        LocalExpressionProvider.expression = orig


class DataAccess:
    """Permission-checked feature loader with unified DataIdentity and v4 parquet cache."""

    def __init__(self, cfg: dict, level: AccessLevel, market: Optional[str] = None):
        self.cfg = cfg
        self.level = level
        self._explicit_market = market
        self.market = market or str(cfg["data"]["market"])
        self.cache_dir = resolve_path(cfg["data"]["cache_dir"])
        self._cfg_sig: Optional[str] = None
        self._segments: Optional[Dict[str, Tuple[str, str]]] = None
        self._buffer_ends: Dict[str, str] = {}
        self._snap_tuple: Optional[Tuple[str, str, str]] = None

    def _sync_config_state(self) -> None:
        """Invalidate cached segments and snapshot digests whenever cfg['data'] mutates."""
        dcfg = self.cfg.get("data", {})
        sig = json.dumps([dcfg, self._explicit_market], sort_keys=True, default=str)
        if sig != self._cfg_sig:
            self._cfg_sig = sig
            self.market = self._explicit_market or str(dcfg["market"])
            self.cache_dir = resolve_path(dcfg["cache_dir"])
            self._segments = None
            self._buffer_ends = {}
            self._snap_tuple = None

    def _verified_digests(self, market: Optional[str] = None) -> Tuple[str, str, str]:
        self._sync_config_state()
        mkt = market or self.market
        dcfg = self.cfg["data"]
        provider_root = resolve_path(dcfg["provider_uri"]).resolve()
        bm = str(dcfg.get("benchmark", "SH000300"))
        man_path = _resolve_manifest_path(self.cfg, provider_root)
        if mkt == self.market:
            if self._snap_tuple is None:
                self._snap_tuple = compute_dataset_snapshot(provider_root, mkt, bm, manifest_path=man_path)
            return self._snap_tuple
        return compute_dataset_snapshot(provider_root, mkt, bm, manifest_path=man_path)

    def _snapshot_id(self) -> str:
        """Return explicit snapshot_id tag if set, else verified content digest (never calendar-only or 'default')."""
        self._sync_config_state()
        content_digest, _, _ = self._verified_digests()
        if "snapshot_id" in self.cfg.get("data", {}):
            tag = str(self.cfg["data"]["snapshot_id"]).strip()
            if not tag:
                raise DataIdentityError("Explicit data.snapshot_id must be non-empty")
            return tag
        return content_digest

    def calendar_digest(self) -> str:
        _, cal_dig, _ = self._verified_digests()
        return cal_dig

    def constituents_digest(self, market: Optional[str] = None) -> str:
        _, _, const_dig = self._verified_digests(market=market)
        return const_dig

    # ---------------- segments & identity ----------------
    def segments(self) -> Dict[str, Tuple[str, str]]:
        self._sync_config_state()
        if self._segments is None:
            raw = dict(self.cfg["data"]["segments"])
            cal = self.calendar(raw["factor_train"][0], raw["final_test"][1])
            segs = apply_embargo(raw, cal, int(self.cfg["data"].get("embargo_days", 0)))
            check_no_overlap(segs)
            ft_start = segs.get("final_test", ("", ""))[0]
            for k, v in self.cfg["data"].get("test_subsegments", {}).items():
                s0 = max(str(v[0]), ft_start) if ft_start else str(v[0])
                segs[k] = (s0, str(v[1]))
            self._segments = segs
        return self._segments

    def segment(self, name: str) -> Tuple[str, str]:
        if name not in ALLOWED[self.level]:
            raise SegmentPermissionError(f"access level '{self.level.value}' may not read segment '{name}'")
        return self.segments()[name]

    def max_visible_date(self) -> str:
        return max(self.segment(s)[1] for s in ALLOWED[self.level] if s in self.segments())

    def segment_buffer_end(self, segment: str) -> str:
        """Return the trusted embargo buffer end date for ``segment`` (never crosses into next active segment)."""
        start, end = self.segment(segment)
        if segment in self._buffer_ends:
            return self._buffer_ends[segment]
        buffer_end = end
        if segment in SEGMENT_ORDER:
            idx = SEGMENT_ORDER.index(segment)
            if idx + 1 < len(SEGMENT_ORDER):
                next_seg = SEGMENT_ORDER[idx + 1]
                all_segs = self.segments()
                if next_seg in all_segs:
                    next_start = all_segs[next_seg][0]
                    cal = self.calendar(start, next_start)
                    if next_start in cal:
                        next_idx = cal.index(next_start)
                        if next_idx > 0:
                            buffer_end = cal[next_idx - 1]
        self._buffer_ends[segment] = buffer_end
        return buffer_end

    def segment_identity(self, segment: str, market: Optional[str] = None) -> SegmentIdentity:
        """Return complete immutable identity for ``segment`` (permission-checked)."""
        start, raw_end = self.segment(segment)
        end = min(raw_end, self.max_visible_date())
        buf_end = self.segment_buffer_end(segment)
        mkt = market or self.market
        dcfg = self.cfg["data"]
        provider_uri = str(resolve_path(dcfg["provider_uri"]).resolve())
        content_dig, cal_dig, const_dig = self._verified_digests(market=mkt)
        snap_tag = str(dcfg.get("snapshot_id", "")).strip()
        return SegmentIdentity(
            schema_version=CACHE_SCHEMA_VERSION,
            provider_uri=provider_uri,
            snapshot_tag=snap_tag,
            content_digest=content_dig,
            calendar_digest=cal_dig,
            constituents_digest=const_dig,
            market=mkt,
            benchmark=str(dcfg.get("benchmark", "SH000300")),
            segment=segment,
            start=start,
            end=end,
            embargo_days=int(dcfg.get("embargo_days", 0)),
            buffer_end=buf_end,
            label_spec=str(dcfg.get("label", "Ref($close, -2) / Ref($close, -1) - 1")),
        )

    def data_identity(self, market: Optional[str] = None) -> DataIdentity:
        """Return complete immutable identity across all segments visible at ``self.level``."""
        self._sync_config_state()
        mkt = market or self.market
        dcfg = self.cfg["data"]
        provider_uri = str(resolve_path(dcfg["provider_uri"]).resolve())
        content_dig, cal_dig, const_dig = self._verified_digests(market=mkt)
        snap_tag = str(dcfg.get("snapshot_id", "")).strip()
        all_segs = self.segments()
        max_vis = self.max_visible_date()
        vis_tuples: List[Tuple[str, str, str, str]] = []
        for s in ALLOWED[self.level]:
            if s in all_segs:
                st, en = all_segs[s]
                vis_tuples.append((s, st, min(en, max_vis), self.segment_buffer_end(s)))
        return DataIdentity(
            schema_version=CACHE_SCHEMA_VERSION,
            provider_uri=provider_uri,
            snapshot_tag=snap_tag,
            content_digest=content_dig,
            calendar_digest=cal_dig,
            constituents_digest=const_dig,
            market=mkt,
            benchmark=str(dcfg.get("benchmark", "SH000300")),
            embargo_days=int(dcfg.get("embargo_days", 0)),
            label_spec=str(dcfg.get("label", "Ref($close, -2) / Ref($close, -1) - 1")),
            visible_segments=tuple(vis_tuples),
        )

    # ---------------- qlib queries ----------------
    def calendar(self, start: str, end: str) -> List[str]:
        content_dig, _, _ = self._verified_digests()
        init_qlib(self.cfg, verified_digest=content_dig)
        from qlib.data import D

        return [str(d)[:10] for d in D.calendar(start_time=start, end_time=end, freq="day")]

    def load(self, exprs: Dict[str, str], segment: str, market: Optional[str] = None):
        """Load expressions for one segment. Returns DataFrame indexed (datetime, instrument), columns = keys."""
        start, end = self.segment(segment)
        return self.load_range(exprs, start, end, market)

    def load_range(self, exprs: Dict[str, str], start: str, end: str, market: Optional[str] = None):
        """Range load; ``end`` is clipped to the latest date visible at this access level."""
        import pandas as pd

        self._sync_config_state()
        end = min(end, self.max_visible_date())
        mkt = market or self.market
        dcfg = self.cfg["data"]
        provider_uri = str(resolve_path(dcfg["provider_uri"]).resolve())
        content_dig, cal_dig, const_dig = self._verified_digests(market=mkt)
        snap_tag = str(dcfg.get("snapshot_id", "")).strip()
        key = hashlib.sha256(
            json.dumps(
                [
                    CACHE_SCHEMA_VERSION,
                    "feat",
                    sorted(exprs.items()),
                    start,
                    end,
                    mkt,
                    provider_uri,
                    snap_tag,
                    content_dig,
                    cal_dig,
                    const_dig,
                ]
            ).encode("utf-8")
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            # Ensure global Qlib provider conflict check still runs before serving cached reads
            init_qlib(self.cfg, verified_digest=content_dig)
            return pd.read_parquet(fp)
        init_qlib(self.cfg, verified_digest=content_dig)
        from qlib.data import D

        inst = D.instruments(mkt)
        names, fields = list(exprs.keys()), list(exprs.values())
        with _causal_qlib_query():
            df = D.features(inst, fields, start_time=start, end_time=end, freq="day")
        df.columns = names
        df = df.swaplevel().sort_index()  # -> (datetime, instrument)
        df.index.names = ["datetime", "instrument"]
        fp.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(fp)
        return df

    def forward_return(self, h: int, segment: str, market: Optional[str] = None) -> pd.Series:
        """Trusted multi-day forward return with embargo buffer.

        Evaluates (close_{t+h+1} / close_{t+1}) - 1 using prices up to the embargo buffer boundary
        (the trading day immediately preceding the next active segment). Samples exceeding the buffer
        evaluate to NaN.
        """
        import pandas as pd

        if h < 1:
            raise ValueError(f"h must be >= 1, got {h}")
        seg_id = self.segment_identity(segment, market=market)
        start, end, buffer_end, mkt = seg_id.start, seg_id.end, seg_id.buffer_end, seg_id.market
        key = hashlib.sha256(
            json.dumps([CACHE_SCHEMA_VERSION, "fwd", int(h), seg_id.token()]).encode("utf-8")
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            init_qlib(self.cfg, verified_digest=seg_id.content_digest)
            return pd.read_parquet(fp)["label"]

        init_qlib(self.cfg, verified_digest=seg_id.content_digest)
        from qlib.data import D

        inst = D.instruments(mkt)
        with _causal_qlib_query():
            base_df = D.features(inst, ["$close"], start_time=start, end_time=end, freq="day")
        seg_idx = base_df.swaplevel().sort_index().index
        inst_list = sorted(seg_idx.get_level_values("instrument").unique().tolist())

        if buffer_end > end:
            with _causal_qlib_query():
                buf_df = D.features(inst_list, ["$close"], start_time=start, end_time=buffer_end, freq="day")
        else:
            buf_df = base_df

        wide = buf_df["$close"].unstack(level="instrument").sort_index()
        p_entry = wide.shift(-1)
        p_exit = wide.shift(-(h + 1))
        fwd = (p_exit / p_entry - 1.0).astype("float32")
        try:
            s = fwd.stack(future_stack=True).reindex(seg_idx).astype("float32")
        except TypeError:
            s = fwd.stack(dropna=False).reindex(seg_idx).astype("float32")
        s.index.names = ["datetime", "instrument"]
        s.name = "label"
        fp.parent.mkdir(parents=True, exist_ok=True)
        s.to_frame("label").to_parquet(fp)
        return s

    def label(self, segment: str, market: Optional[str] = None) -> pd.Series:
        return self.forward_return(1, segment, market)

    def benchmark_return(self, segment: str, benchmark: Optional[str] = None) -> pd.Series:
        """Trusted daily benchmark returns on segment, enforced under current access level."""
        import pandas as pd

        bm = benchmark or str(self.cfg["data"].get("benchmark", "SH000300"))
        seg_id = self.segment_identity(segment)
        key = hashlib.sha256(
            json.dumps([CACHE_SCHEMA_VERSION, "bench", bm, seg_id.token()]).encode("utf-8")
        ).hexdigest()[:24]
        fp = self.cache_dir / f"{key}.parquet"
        if fp.exists():
            init_qlib(self.cfg, verified_digest=seg_id.content_digest)
            return pd.read_parquet(fp)["bench"]

        init_qlib(self.cfg, verified_digest=seg_id.content_digest)
        from qlib.data import D

        with _causal_qlib_query():
            df = D.features([bm], ["$close / Ref($close, 1) - 1"], start_time=seg_id.start, end_time=seg_id.end, freq="day")
        s = df.iloc[:, 0].droplevel("instrument").sort_index().astype("float32")
        s.index.name = "datetime"
        s.name = "bench"
        fp.parent.mkdir(parents=True, exist_ok=True)
        s.to_frame("bench").to_parquet(fp)
        return s
