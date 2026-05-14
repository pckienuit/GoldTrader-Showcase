"""
Fine-tuned sweep: best threshold + lower fixed-risk to control DD.
"""
from __future__ import annotations
import sys, json, logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import numpy as np

logging.basicConfig(level=logging.WARNING, format="%(message)s", handlers=[logging.StreamHandler(sys.stdout)])

import config

def run_single(threshold, fixed_risk, df_m30, df_h1, adapter, balance=10000.0):
    config.MIN_FUZZY_CONFIDENCE = threshold
    from backtest.walk_forward import WalkForwardValidator
    validator = WalkForwardValidator(df_m30, df_h1, adapter, balance, fixed_risk_pct=fixed_risk)
    result = validator.run()
    m = result.aggregate
    return {
        "threshold": threshold, "fixed_risk": fixed_risk,
        "trades": m.total_trades, "win_rate": round(m.win_rate, 4),
        "profit_factor": round(m.profit_factor, 4),
        "max_drawdown": round(m.max_drawdown, 4),
        "net_profit": round(m.net_profit, 2), "sharpe": round(m.sharpe, 4),
        "avg_trade": round(m.avg_trade, 2),
        "worst_pf": round(min(w.metrics.profit_factor for w in result.per_window), 4),
        "worst_dd": round(max(w.metrics.max_drawdown for w in result.per_window), 4),
        "passes": m.passes_all(),
    }

def main():
    from run_backtest import load_csv, make_adapter
    df_m30 = load_csv("data/XAUUSDm_M30.csv", "M30")
    df_h1  = load_csv("data/XAUUSDm_H1.csv",  "H1")
    adapter = make_adapter("XAUUSDm")

    # Grid: threshold x fixed_risk
    combos = [
        # Best thresholds from first sweep x risk levels
        (0.12, None),  # dynamic risk
        (0.15, None),
        (0.18, None),
        (0.15, 0.005),  # fixed 0.5%
        (0.15, 0.007),  # fixed 0.7%
        (0.12, 0.005),
        (0.12, 0.007),
        (0.18, 0.005),
        (0.18, 0.007),
    ]

    results = []
    for t, fr in combos:
        label = f"dynamic" if fr is None else f"{fr:.1%}"
        print(f"\n--- threshold={t:.2f}  risk={label} ---")
        r = run_single(t, fr, df_m30, df_h1, adapter)
        results.append(r)
        print(f"  T={r['trades']}  WR={r['win_rate']:.1%}  PF={r['profit_factor']:.3f}  "
              f"DD={r['max_drawdown']:.1%}  Sharpe={r['sharpe']:.3f}  Net={r['net_profit']:.0f}  "
              f"WrstPF={r['worst_pf']:.3f}  {'PASS' if r['passes'] else 'FAIL'}")

    print(f"\n{'='*90}")
    print(f"  FINE-TUNED RESULTS")
    print(f"{'='*90}")
    print(f"{'Thresh':>7} {'Risk':>8} {'Trades':>7} {'WR':>6} {'PF':>7} {'DD':>6} {'Sharpe':>7} {'Net':>8} {'WPF':>6} {'Pass':>5}")
    print("-" * 90)
    for r in sorted(results, key=lambda x: x['profit_factor'], reverse=True):
        rk = "dyn" if r['fixed_risk'] is None else f"{r['fixed_risk']:.1%}"
        print(f"{r['threshold']:>7.2f} {rk:>8} {r['trades']:>7} {r['win_rate']:>5.1%} {r['profit_factor']:>7.3f} "
              f"{r['max_drawdown']:>5.1%} {r['sharpe']:>7.3f} {r['net_profit']:>8.0f} "
              f"{r['worst_pf']:>6.3f} {'YES' if r['passes'] else 'no':>5}")

    with open("results/finetune_sweep.json", "w") as f:
        json.dump(results, f, indent=2)

if __name__ == "__main__":
    main()
