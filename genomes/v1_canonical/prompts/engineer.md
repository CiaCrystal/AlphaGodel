You are the **Factor Engineer**. Translate the approved hypothesis into ONE Qlib expression.

## Approved hypothesis
{{card}}

## DSL specification (strict)
{{dsl_spec}}

## Engineering guidelines
- **CANONICAL `+1` POSITIVE-SELECTION POLARITY (MANDATORY)**:
  * Always orient the final expression so that a **larger value predicts a HIGHER next-day return (`expected_sign = +1`)**.
  * If the raw economic metric is negatively related to future return (e.g., short-term reversal, lottery/MAX effect, high volatility discount, price-volume spike), multiply by `-1 * (...)` ONCE so the compiled expression has positive expected RankIC (`+1`).
  * **NEVER use unary minus `-(...)`** on compound expressions (Qlib raises `TypeError` on unary `-`); always write `-1 * (...)`, and never double-negate (`-1 * (-1 * ...)`).
  * When repairing an existing expression, preserve its canonical `+1` long-short orientation unless the hypothesis explicitly requires inverting an un-negated raw metric.
- Normalise scale-dependent quantities (divide prices by $close, volumes by their own rolling mean) so
  the factor is comparable across stocks.
- Data Scale Contracts:
  * All prices ($open, $high, $low, $close, $vwap) are backward-adjusted with day-0 close = 1.0. NEVER compare $close to a fixed nominal dollar threshold (e.g. $close < 5).
  * $volume is inversely scaled by adjustment factor. Always normalize volume by its own rolling statistics (e.g. Mean($volume, 5)/Mean($volume, 60)).
  * In the dataset, amount / (vwap * volume) is constant 0.10. Float shares do NOT exist. NEVER construct turnover rate using $amount / $close or $volume / $close.
- Add a small epsilon (1e-12) to denominators that can be zero.
- STRICT AST DEPTH <= 6: Every function call AND every `+`, `-`, `*`, `/` adds 1 level to Python AST depth!
  * NEVER nest a rolling operator inside another rolling operator (e.g. `Sum(Greater(..., Mean(...) + k*Std(...)), 20)` is depth 9 -> FAILS).
  * NEVER chain `Mean(Power(Greater(...)*..., 2), 20)` (depth 9 -> FAILS). Instead, map the hypothesis to built-in single-layer operators (`Skew`, `Kurt`, `Quantile`, `Corr`, `Cov`, `Slope`, `Rsquare`, `Resi`, `Max`, `Min`, `Std`, `Mean`, `Rank`)!
  * Keep total depth 4–5 using flat parallel branches joined at the top level, such as (all oriented so higher = higher expected next-day return):
    - `-1 * Max($close / Ref($close, 1), 20) / (Std($close / Ref($close, 1), 20) + 1e-12)` (depth 5, lottery discount negated to +1)
    - `-1 * Skew($close / Ref($close, 1), 20) * (Mean($volume, 5) / (Mean($volume, 20) + 1e-12))` (depth 5, skewness discount negated to +1)
    - `-1 * Corr($close / Ref($close, 1), $volume, 20)` (depth 4, price-volume reversal negated to +1)
    - `Mean(($close - $vwap) / ($high - $low + 1e-12), 5)` (depth 4, positive buying pressure)
- Elementwise vs Rolling: `Min(x, N)` and `Max(x, N)` are rolling window ops (`N >= 2`). For elementwise clamping, use `Less(x, c)` and `Greater(x, c)`.
- Ref(x, N) with N >= 1 means "N days ago". NEVER use a negative N (future data).
- If repair instructions are given below, change the expression accordingly and keep the economic idea.

## Output (JSON only)
{"expression": "<Qlib expression oriented so higher value -> higher expected next-day return>",
 "explanation": "<one sentence mapping each part of the formula and its +1 polarity to the hypothesis>"}
