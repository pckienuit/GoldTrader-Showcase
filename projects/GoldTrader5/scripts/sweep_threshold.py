"""
Sweep MIN_FUZZY_CONFIDENCE thresholds to find optimal value.
Uses fixed-risk to isolate signal quality from lot-sizing effects.
"""
from __future__ import annotations
import sys, json, logging, os
from pathlib import Path

# Ensure project root is on path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import numpy as np

logging.basicConfig(level=logging.WARNING, format="%(message)s", handlers=[logging.StreamHandler(sys.stdout)])

# Patch config before importing engine
import config

def run_single(threshold: float, df_m30, df_h1, adapter, balance=10000.0):
    """Run walk-forward with a specific threshold, return aggregate metrics."""
    config.MIN_FUZZY_CONFIDENCE = threshold
    
    from backtest.walk_forward import WalkForwardValidator
    from backtest.report import compute_metrics
    
    validator = WalkForwardValidator(
        df_m30, df_h1, adapter, balance,
        fixed_risk_pct=0.01,  # Fixed 1% to remove lot-skip noise
    )
    result = validator.run()
    m = result.aggregate
    return {
        "threshold": threshold,
        "trades": m.total_trades,
        "win_rate": round(m.win_rate, 4),
        "profit_factor": round(m.profit_factor, 4),
        "max_drawdown": round(m.max_drawdown, 4),
        "net_profit": round(m.net_profit, 2),
        "sharpe": round(m.sharpe, 4),
        "avg_trade": round(m.avg_trade, 2),
        "expectancy": round(m.expectancy, 2),
        "worst_pf": round(min(w.metrics.profit_factor for w in result.per_window), 4),
        "worst_dd": round(max(w.metrics.max_drawdown for w in result.per_window), 4),
        "passes": m.passes_all(),
    }


def main():
    from run_backtest import load_csv, make_adapter
    
    df_m30 = load_csv("data/XAUUSDm_M30.csv", "M30")
    df_h1  = load_csv("data/XAUUSDm_H1.csv",  "H1")
    adapter = make_adapter("XAUUSDm")
    
    thresholds = [0.10, 0.12, 0.15, 0.18, 0.20, 0.22, 0.25, 0.28, 0.30]
    
    results = []
    for t in thresholds:
        print(f"\n{'='*60}")
        print(f"  Testing threshold = {t:.2f}")
        print(f"{'='*60}")
        r = run_single(t, df_m30, df_h1, adapter)
        results.append(r)
        print(f"  trades={r['trades']}  WR={r['win_rate']:.1%}  PF={r['profit_factor']:.3f}  "
              f"DD={r['max_drawdown']:.1%}  Sharpe={r['sharpe']:.3f}  NetPnL={r['net_profit']:.0f}  "
              f"WorstPF={r['worst_pf']:.3f}  PASS={r['passes']}")
    
    # Summary table
    print(f"\n{'='*80}")
    print(f"  OPTIMIZATION SUMMARY (fixed-risk=1%)")
    print(f"{'='*80}")
    print(f"{'Thresh':>7} {'Trades':>7} {'WR':>7} {'PF':>7} {'MaxDD':>7} {'Sharpe':>7} {'NetPnL':>8} {'WrstPF':>7} {'Pass':>5}")
    print("-" * 80)
    
    best_pf = 0
    best_t  = None
    for r in results:
        flag = " <<< " if r['profit_factor'] > best_pf and r['passes'] else ""
        if r['profit_factor'] > best_pf and r['passes']:
            best_pf = r['profit_factor']
            best_t  = r['threshold']
        print(f"{r['threshold']:>7.2f} {r['trades']:>7} {r['win_rate']:>6.1%} {r['profit_factor']:>7.3f} "
              f"{r['max_drawdown']:>6.1%} {r['sharpe']:>7.3f} {r['net_profit']:>8.0f} "
              f"{r['worst_pf']:>7.3f} {'YES' if r['passes'] else 'no':>5}{flag}")
    
    print(f"\nBest threshold (highest PF that passes): {best_t}")
    
    # Save results
    Path("results").mkdir(exist_ok=True)
    with open("results/threshold_sweep.json", "w") as f:
        json.dump(results, f, indent=2)
    print("Results saved to results/threshold_sweep.json")


if __name__ == "__main__":
    main()
