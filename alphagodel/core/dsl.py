"""Qlib expression DSL: parsing, whitelist validation, static look-ahead check, AST metrics, similarity.

Qlib expressions are Python-like (``Mean($close, 5) / $close - 1``), so we replace ``$field`` with a
placeholder identifier and parse with Python's ``ast``. No code is ever executed here.

Owner: P2. Fully implemented (pure Python); see tests/test_dsl.py.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

FIELD_PREFIX = "F__"
_FIELD_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")

DEFAULT_FIELDS = ("open", "high", "low", "close", "volume", "amount", "vwap")

# operator name -> signature kind
#   "e"      : (expr)
#   "ee"     : (expr|const, expr|const)
#   "eee"    : (expr, expr, expr)              If
#   "eN"     : (expr, window)                  rolling
#   "eNq"    : (expr, window, quantile)        Quantile
#   "eeN"    : (expr, expr, window)            Corr / Cov
#   "ep"     : (expr, power)                   Power
OPERATORS: Dict[str, str] = {
    "Abs": "e", "Sign": "e", "Log": "e", "Not": "e",
    "Power": "ep",
    "Add": "ee", "Sub": "ee", "Mul": "ee", "Div": "ee",
    "Greater": "ee", "Less": "ee",
    "Gt": "ee", "Ge": "ee", "Lt": "ee", "Le": "ee", "Eq": "ee", "Ne": "ee",
    "And": "ee", "Or": "ee",
    "If": "eee",
    "Ref": "eN",
    "Mean": "eN", "Sum": "eN", "Std": "eN", "Var": "eN", "Skew": "eN", "Kurt": "eN",
    "Max": "eN", "Min": "eN", "IdxMax": "eN", "IdxMin": "eN", "Med": "eN", "Mad": "eN",
    "Rank": "eN", "Count": "eN", "Delta": "eN", "Slope": "eN", "Rsquare": "eN", "Resi": "eN",
    "WMA": "eN", "EMA": "eN",
    "Quantile": "eNq",
    "Corr": "eeN", "Cov": "eeN",
}

_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.BitAnd, ast.BitOr)
_ALLOWED_CMPOPS = (ast.Gt, ast.Lt, ast.GtE, ast.LtE, ast.Eq, ast.NotEq)
_ALLOWED_UNARY = (ast.USub, ast.UAdd)


@dataclass
class DSLCheck:
    ok: bool
    expression: str
    errors: List[str] = field(default_factory=list)
    lookahead: bool = False
    depth: int = 0
    n_ops: int = 0
    fields: Set[str] = field(default_factory=set)
    windows: List[float] = field(default_factory=list)
    subtrees: Set[str] = field(default_factory=set)


def _to_python(expr: str) -> str:
    return _FIELD_RE.sub(lambda m: FIELD_PREFIX + m.group(1).lower(), expr.strip())


def _to_qlib(src: str) -> str:
    return re.sub(FIELD_PREFIX + r"([a-z_][a-z0-9_]*)", r"$\1", src)


def _const_value(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _const_value(node.operand)
        if v is not None:
            return -v if isinstance(node.op, ast.USub) else v
    return None


class _Validator:
    def __init__(self, fields_allowed: Tuple[str, ...], max_depth: int, max_window: int, min_window: int):
        self.fields_allowed = set(fields_allowed)
        self.max_depth = max_depth
        self.max_window = max_window
        self.min_window = min_window
        self.errors: List[str] = []
        self.lookahead = False
        self.fields: Set[str] = set()
        self.windows: List[float] = []
        self.subtrees: Set[str] = set()
        self.n_ops = 0

    # returns depth of node
    def visit(self, node: ast.AST) -> int:
        if isinstance(node, ast.Expression):
            return self.visit(node.body)
        if isinstance(node, ast.Name):
            if not node.id.startswith(FIELD_PREFIX):
                self.errors.append(f"unknown identifier '{node.id}' (fields must be written as $name)")
                return 0
            name = node.id[len(FIELD_PREFIX):]
            if name not in self.fields_allowed:
                self.errors.append(f"field '${name}' not allowed; allowed: {sorted(self.fields_allowed)}")
            self.fields.add(name)
            return 0
        if _const_value(node) is not None:
            return 0
        if isinstance(node, ast.Constant):
            self.errors.append(f"unsupported constant {node.value!r}")
            return 0
        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, _ALLOWED_BINOPS):
                self.errors.append(f"binary operator {type(node.op).__name__} not allowed")
            self._op(node)
            return 1 + max(self.visit(node.left), self.visit(node.right))
        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, _ALLOWED_UNARY):
                self.errors.append(f"unary operator {type(node.op).__name__} not allowed")
            return self.visit(node.operand)
        if isinstance(node, ast.Compare):
            if len(node.ops) != 1 or not isinstance(node.ops[0], _ALLOWED_CMPOPS):
                self.errors.append("only single binary comparisons are allowed (a > b)")
            self._op(node)
            return 1 + max([self.visit(node.left)] + [self.visit(c) for c in node.comparators])
        if isinstance(node, ast.Call):
            return self._call(node)
        self.errors.append(f"syntax element {type(node).__name__} not allowed")
        return 0

    def _op(self, node: ast.AST) -> None:
        self.n_ops += 1
        try:
            self.subtrees.add(ast.unparse(node))
        except Exception:  # pragma: no cover
            pass

    def _window(self, op: str, node: ast.AST) -> None:
        v = _const_value(node)
        if v is None:
            self.errors.append(f"{op}: window must be a numeric constant")
            return
        if op == "Ref":
            if v < 0:
                self.lookahead = True
                self.errors.append(f"LOOKAHEAD: Ref(..., {v:g}) reads future data (negative shift)")
            elif v > self.max_window:
                self.errors.append(f"Ref: shift {v:g} > max_window {self.max_window}")
            self.windows.append(v)
            return
        if op == "EMA" and 0 < v < 1:  # EMA(x, alpha)
            self.windows.append(v)
            return
        if v != int(v):
            self.errors.append(f"{op}: window must be an integer, got {v:g}")
        if v < self.min_window or v > self.max_window:
            self.errors.append(f"{op}: window {v:g} outside [{self.min_window}, {self.max_window}]")
        self.windows.append(v)

    def _call(self, node: ast.Call) -> int:
        if not isinstance(node.func, ast.Name):
            self.errors.append("only plain operator calls are allowed")
            return 0
        op = node.func.id
        if node.keywords:
            self.errors.append(f"{op}: keyword arguments are not allowed")
        sig = OPERATORS.get(op)
        if sig is None:
            self.errors.append(f"operator '{op}' not in whitelist")
            return 1 + max([self.visit(a) for a in node.args] or [0])
        if len(node.args) != len(sig):
            self.errors.append(f"{op}: expects {len(sig)} args, got {len(node.args)}")
            return 1 + max([self.visit(a) for a in node.args] or [0])
        self._op(node)
        depths = []
        for kind, arg in zip(sig, node.args):
            if kind == "e":
                depths.append(self.visit(arg))
            elif kind == "N":
                self._window(op, arg)
            elif kind == "q":
                q = _const_value(arg)
                if q is None or not (0 < q < 1):
                    self.errors.append(f"{op}: quantile must be a constant in (0,1)")
            elif kind == "p":
                if _const_value(arg) is None:
                    depths.append(self.visit(arg))
        return 1 + max(depths or [0])


def check_expression(
    expr: str,
    fields_allowed: Tuple[str, ...] = DEFAULT_FIELDS,
    max_depth: int = 6,
    max_window: int = 250,
    min_window: int = 2,
    allow_constant_factor: bool = False,
) -> DSLCheck:
    """Validate a Qlib expression. Never executes it."""
    res = DSLCheck(ok=False, expression=(expr or "").strip())
    if not res.expression:
        res.errors.append("empty expression")
        return res
    if len(res.expression) > 600:
        res.errors.append("expression too long (>600 chars)")
        return res
    try:
        tree = ast.parse(_to_python(res.expression), mode="eval")
    except SyntaxError as e:
        res.errors.append(f"syntax error: {e.msg}")
        return res
    v = _Validator(tuple(f.lower().lstrip("$") for f in fields_allowed), max_depth, max_window, min_window)
    depth = v.visit(tree)
    res.depth, res.n_ops, res.fields, res.windows = depth, v.n_ops, v.fields, v.windows
    res.subtrees = {_to_qlib(s) for s in v.subtrees}
    res.lookahead = v.lookahead
    res.errors.extend(v.errors)
    if depth > max_depth:
        res.errors.append(f"AST depth {depth} > max_depth {max_depth}")
    if not v.fields and not allow_constant_factor:
        res.errors.append("constant factor: expression references no data field")
    res.ok = not res.errors
    return res


def check_with_config(expr: str, cfg: dict) -> DSLCheck:
    d = cfg.get("dsl", {})
    fields_allowed = tuple(f.lstrip("$") for f in cfg.get("data", {}).get("fields", DEFAULT_FIELDS))
    return check_expression(
        expr,
        fields_allowed=fields_allowed,
        max_depth=d.get("max_depth", 6),
        max_window=d.get("max_window", 250),
        min_window=d.get("min_window", 2),
        allow_constant_factor=d.get("allow_constant_factor", False),
    )


def subtree_similarity(a: str, b: str) -> float:
    """Jaccard similarity of operator subtrees (AlphaAgent-style structural originality)."""
    sa, sb = check_expression(a).subtrees, check_expression(b).subtrees
    if not sa and not sb:
        return 0.0
    return len(sa & sb) / max(1, len(sa | sb))


def max_subtree_similarity(expr: str, others: List[str]) -> float:
    return max([subtree_similarity(expr, o) for o in others] or [0.0])


# ------------------------------------------------------------------ pure AST polarity helpers (zero data access)
def _positive_const_node(v: float) -> ast.AST:
    av = abs(v)
    return ast.Constant(value=int(av) if av == int(av) else av)


def _extract_top_level_negation(node: ast.AST) -> Tuple[bool, ast.AST]:
    """Inspect only the top-level unary/multiplicative spine to detect & strip explicit negation.

    Never reads market data and never crosses ``Add`` / ``Sub`` (except ``0 - expr``) or non-Mul/Div calls.
    Returns ``(is_negated, stripped_node)``.
    """
    if isinstance(node, ast.Expression):
        return _extract_top_level_negation(node.body)
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.UAdd):
            return _extract_top_level_negation(node.operand)
        if isinstance(node.op, ast.USub) and _const_value(node) is None:
            neg, inner = _extract_top_level_negation(node.operand)
            return (not neg), inner
        return False, node
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Sub) and _const_value(node.left) == 0.0:
            neg_r, inner_r = _extract_top_level_negation(node.right)
            return (not neg_r), inner_r
        if isinstance(node.op, (ast.Mult, ast.Div)):
            is_mult = isinstance(node.op, ast.Mult)
            lv = _const_value(node.left)
            rv = _const_value(node.right)
            if lv is not None and lv < 0:
                neg_r, inner_r = _extract_top_level_negation(node.right)
                if is_mult and lv == -1.0:
                    return (not neg_r), inner_r
                new_node = ast.BinOp(left=_positive_const_node(lv), op=node.op, right=inner_r)
                return (not neg_r), new_node
            if rv is not None and rv < 0:
                neg_l, inner_l = _extract_top_level_negation(node.left)
                if rv == -1.0:
                    return (not neg_l), inner_l
                new_node = ast.BinOp(left=inner_l, op=node.op, right=_positive_const_node(rv))
                return (not neg_l), new_node
            neg_l, inner_l = _extract_top_level_negation(node.left)
            neg_r, inner_r = _extract_top_level_negation(node.right)
            if neg_l or neg_r:
                return (neg_l ^ neg_r), ast.BinOp(left=inner_l, op=node.op, right=inner_r)
            return False, node
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("Mul", "Div")
        and len(node.args) == 2
        and not node.keywords
    ):
        is_mult = node.func.id == "Mul"
        left, right = node.args
        lv, rv = _const_value(left), _const_value(right)
        if lv is not None and lv < 0:
            neg_r, inner_r = _extract_top_level_negation(right)
            if is_mult and lv == -1.0:
                return (not neg_r), inner_r
            return (not neg_r), ast.Call(func=node.func, args=[_positive_const_node(lv), inner_r], keywords=[])
        if rv is not None and rv < 0:
            neg_l, inner_l = _extract_top_level_negation(left)
            if rv == -1.0:
                return (not neg_l), inner_l
            return (not neg_l), ast.Call(func=node.func, args=[inner_l, _positive_const_node(rv)], keywords=[])
        neg_l, inner_l = _extract_top_level_negation(left)
        neg_r, inner_r = _extract_top_level_negation(right)
        if neg_l or neg_r:
            return (neg_l ^ neg_r), ast.Call(func=node.func, args=[inner_l, inner_r], keywords=[])
        return False, node
    return False, node


def has_top_level_negation(expr: str) -> bool:
    """Return True iff the expression carries a net explicit top-level negation (pure AST check)."""
    s = (expr or "").strip()
    if not s:
        return False
    try:
        tree = ast.parse(_to_python(s), mode="eval")
    except SyntaxError:
        return False
    neg, _ = _extract_top_level_negation(tree)
    return bool(neg)


def strip_top_level_negation(expr: str) -> str:
    """Remove explicit top-level negation from a Qlib expression (pure AST rewrite)."""
    s = (expr or "").strip()
    if not s:
        return s
    try:
        tree = ast.parse(_to_python(s), mode="eval")
    except SyntaxError:
        return s
    neg, inner = _extract_top_level_negation(tree)
    if not neg:
        return s
    return _to_qlib(ast.unparse(inner))


def wrap_top_level_negation(expr: str) -> str:
    """Toggle top-level negation cleanly using Qlib-safe ``-1 * (...)`` (or strip if already negated)."""
    s = (expr or "").strip()
    if not s:
        return s
    if has_top_level_negation(s):
        return strip_top_level_negation(s)
    return f"-1 * ({s})"


def align_expected_sign(expr: str, expected_sign: int) -> int:
    """Pure static polarity alignment: if expected_sign == -1 and expr already has top-level negation,
    normalize expected_sign to canonical +1 (eliminating double-negation collision without touching data)."""
    sign = 1 if int(expected_sign) >= 0 else -1
    if sign == -1 and has_top_level_negation(expr):
        return 1
    return sign
