"""AlphaGodel: significance-gated, recursively self-improving LLM alpha research on Qlib.

Package layout
--------------
- ``alphagodel.core``   protected kernel (data, DSL, evaluator, gate, LLM, budget, integrity). Hash-locked.
- ``alphagodel.tools``  protected ReAct tools for IC-decay diagnosis.
- ``alphagodel.agents`` inner-loop Agent Team runtime (driven by a genome).
- ``alphagodel.meta``   outer-loop self-modification (genome, patcher, archive, gate orchestration).
- ``alphagodel.audit``  Safe-RSI audit (honeypot, DSR/PBO, gap curves, bloat, calibration).
"""

__version__ = "0.1.0"
