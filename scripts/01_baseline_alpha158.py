"""B1 baseline: Alpha158 + LightGBM on Factor-Valid (owner P2).

    python scripts/01_baseline_alpha158.py --eval-segment factor_valid

Development CLI is strictly restricted to factor_valid. Restricted segments (meta_valid, final_test)
are governed under formal lockbox gating after freeze.
Verified against Qlib 0.9.7; saves predictions and daily backtest report to runs/baseline_alpha158/.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphagodel.config import load_config, resolve_path  # noqa: E402
from alphagodel.core.backtest import run_backtest  # noqa: E402
from alphagodel.core.data import AccessLevel, DataAccess, init_qlib  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Alpha158 + LightGBM baseline on factor_valid")
    ap.add_argument("--config", default="configs/base.yaml")
    ap.add_argument(
        "--eval-segment",
        default="factor_valid",
        choices=["factor_valid", "meta_valid", "final_test", "test_a", "test_b"],
        help="Evaluation segment (development CLI permits only factor_valid)",
    )
    args = ap.parse_args()
    if args.eval_segment != "factor_valid":
        raise PermissionError(
            f"Development CLI strictly permits --eval-segment factor_valid; got '{args.eval_segment}'. "
            f"Restricted segments are governed by formal lockbox gates post-freeze."
        )
    cfg = load_config(args.config)
    init_qlib(cfg)
    segs = DataAccess(cfg, AccessLevel.INNER)
    tr, va, ev = segs.segment("factor_train"), segs.segment("factor_valid"), segs.segment("factor_valid")

    from qlib.contrib.data.handler import Alpha158
    from qlib.contrib.model.gbdt import LGBModel
    from qlib.data.dataset import DatasetH
    from qlib.workflow import R

    handler = Alpha158(
        instruments=cfg["data"]["market"],
        start_time=tr[0],
        end_time=ev[1],
        fit_start_time=tr[0],
        fit_end_time=tr[1],
    )
    ds = DatasetH(handler, segments={"train": tr, "valid": va, "test": ev})
    p = dict(cfg["composite"]["lgbm_params"])
    model = LGBModel(
        loss="mse",
        learning_rate=p["learning_rate"],
        num_leaves=p["num_leaves"],
        max_depth=p["max_depth"],
        subsample=p["subsample"],
        subsample_freq=1,
        colsample_bytree=p["colsample_bytree"],
        lambda_l1=p["lambda_l1"],
        lambda_l2=p["lambda_l2"],
        num_boost_round=p["num_boost_round"],
        early_stopping_rounds=p["early_stopping_rounds"],
    )
    with R.start(experiment_name="baseline_alpha158", recorder_name=args.eval_segment):
        model.fit(ds)
        pred = model.predict(ds, segment="test")
    out = resolve_path("runs/baseline_alpha158")
    out.mkdir(parents=True, exist_ok=True)
    pred.to_frame("score").to_parquet(out / f"pred_{args.eval_segment}.parquet")
    res = run_backtest(pred, cfg, ev[0], ev[1])
    print(res.metrics)
    res.report.to_csv(out / f"report_{args.eval_segment}.csv")


if __name__ == "__main__":
    main()
