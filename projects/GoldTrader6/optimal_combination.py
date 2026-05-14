"""
Full Optimization - Test all feature combinations.

Find the optimal combination of:
- Trailing Lot
- Session Tuning
- ATR-Trailing (with best params)
- Near-Fill
- Profit Lock
"""

import os
import subprocess
import sys
import json
from pathlib import Path
from itertools import combinations

BASE_DIR = Path(__file__).parent
RESULTS_FILE = BASE_DIR / "full_optimization_result.json"


def run_combination(
    name: str,
    trailing_lot: bool = False,
    session_tuning: bool = False,
    atr_trailing: bool = False,
    near_fill: bool = False,
    profit_lock: bool = False,
) -> dict:
    """Run backtest with specific feature combination."""
    
    script = f'''
import sys
sys.path.insert(0, r"{BASE_DIR}")

import os
import json

os.environ["TRAILING_LOT_ENABLED"] = "true" if {str(trailing_lot)} else "false"
os.environ["SESSION_TUNING_ENABLED"] = "true" if {str(session_tuning)} else "false"
os.environ["TF_TRAILING_ATR_BASED"] = "true" if {str(atr_trailing)} else "false"
os.environ["NEAR_FILL_ENABLED"] = "true" if {str(near_fill)} else "false"
os.environ["PROFIT_LOCK_ENABLED"] = "true" if {str(profit_lock)} else "false"

# Best ATR params from optimization
os.environ["TF_BE_ATR_MULT"] = "99"
os.environ["TF_BE_LOCK_ATR_MULT"] = "0.0"
os.environ["TF_S1_ACT_ATR_MULT"] = "2.5"
os.environ["TF_S1_TRAIL_ATR_MULT"] = "0.8"
os.environ["TF_S2_ACT_ATR_MULT"] = "4.0"
os.environ["TF_S2_TRAIL_ATR_MULT"] = "0.6"

import importlib
import config
importlib.reload(config)

from backtest_isolated import run_backtest_isolated
result = run_backtest_isolated("{name}")

with open(r"{RESULTS_FILE}", "w") as f:
    json.dump(result, f)
print("DONE")
'''
    
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
    )
    
    if result.returncode != 0:
        print(f"    Error: {result.stderr[:200]}")
        return None
    
    if RESULTS_FILE.exists():
        with open(RESULTS_FILE, "r") as f:
            data = json.load(f)
        RESULTS_FILE.unlink()
        return data
    
    return None


def main():
    print("=" * 90)
    print("  GoldTrader6 - Full Feature Combination Optimization")
    print("=" * 90)
    
    # Baseline
    print("\n>>> Testing: BASELINE (no features)", flush=True)
    results = []
    
    baseline = run_combination("BASELINE")
    if baseline:
        results.append(baseline)
        print(f"  Result: Return={baseline['return_pct']:+.2f}%, Sharpe={baseline['sharpe_ratio']:.2f}")
    
    # Test each feature alone
    features = [
        ("Trailing Lot", True, False, False, False, False),
        ("Session Tuning", False, True, False, False, False),
        ("Near-Fill", False, False, False, True, False),
        ("Profit Lock", False, False, False, False, True),
    ]
    
    print("\n>>> Testing individual features...", flush=True)
    for name, tl, st, atr, nf, pl in features:
        print(f"\n>>> Testing: {name}", flush=True)
        result = run_combination(name, tl, st, atr, nf, pl)
        if result:
            results.append(result)
            delta = result['net_pnl'] - baseline['net_pnl']
            print(f"  Result: Return={result['return_pct']:+.2f}%, Delta={delta:+.0f}")
    
    # Test best combinations
    print("\n>>> Testing combinations...", flush=True)
    
    combos = [
        ("TL + ST", True, True, False, False, False),
        ("TL + NF", True, False, False, True, False),
        ("ST + NF", False, True, False, True, False),
        ("TL + ST + NF", True, True, False, True, False),
        ("ALL (no ATR)", True, True, False, True, True),
    ]
    
    for name, tl, st, atr, nf, pl in combos:
        print(f"\n>>> Testing: {name}", flush=True)
        result = run_combination(name, tl, st, atr, nf, pl)
        if result:
            results.append(result)
            delta = result['net_pnl'] - baseline['net_pnl']
            print(f"  Result: Return={result['return_pct']:+.2f}%, Delta={delta:+.0f}")
    
    if results:
        # Sort by return
        results.sort(key=lambda x: x['return_pct'], reverse=True)
        
        print("\n" + "=" * 90)
        print("  RANKING BY RETURN")
        print("=" * 90)
        print(f"{'Rank':<5} {'Config':<30} {'Return':>8} {'Sharpe':>8} {'MaxDD':>8} {'Delta':>10}")
        print("-" * 90)
        
        for i, r in enumerate(results, 1):
            delta = r['net_pnl'] - baseline['net_pnl']
            delta_str = f"${delta:+,.0f}"
            print(f"{i:<5} {r['feature']:<30} {r['return_pct']:>+7.2f}% {r['sharpe_ratio']:>8.2f} "
                  f"{r['max_drawdown']*100:>7.2f}% {delta_str:>10}")
        
        # Best config
        best = results[0]
        print("\n" + "=" * 90)
        print("  OPTIMAL CONFIGURATION")
        print("=" * 90)
        print(f"  Name: {best['feature']}")
        print(f"  Return: {best['return_pct']:+.2f}%")
        print(f"  Sharpe: {best['sharpe_ratio']:.2f}")
        print(f"  Max Drawdown: {best['max_drawdown']*100:.2f}%")
        print(f"  Profit Factor: {best['profit_factor']:.2f}")
        
        delta = best['net_pnl'] - baseline['net_pnl']
        print(f"  Improvement vs Baseline: ${delta:+,.0f} ({delta/baseline['net_pnl']*100:+.1f}%)")
        
        # Export
        import pandas as pd
        df = pd.DataFrame(results)
        df.to_csv('optimal_combination_results.csv', index=False)
        print(f"\n  Results saved to: optimal_combination_results.csv")


if __name__ == "__main__":
    main()
