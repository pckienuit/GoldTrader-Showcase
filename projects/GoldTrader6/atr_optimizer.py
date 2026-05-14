"""
Parameter Optimizer for ATR-Trailing Stop.

Tests multiple parameter combinations to find the optimal configuration.
"""

import os
import subprocess
import sys
import json
from pathlib import Path
from typing import Dict, List, Tuple

BASE_DIR = Path(__file__).parent
RESULTS_FILE = BASE_DIR / "atr_optimization_result.json"


def run_backtest_with_atr_params(
    name: str,
    be_mult: float,
    be_lock: float,
    s1_act: float,
    s1_trail: float,
    s2_act: float,
    s2_trail: float,
) -> Dict:
    """Run backtest with specific ATR parameters."""
    
    script = f'''
import sys
sys.path.insert(0, r"{BASE_DIR}")

import os
import json

# Enable ATR trailing
os.environ["TF_TRAILING_ATR_BASED"] = "true"
os.environ["TRAILING_LOT_ENABLED"] = "false"
os.environ["NEAR_FILL_ENABLED"] = "false"
os.environ["SESSION_TUNING_ENABLED"] = "false"
os.environ["PROFIT_LOCK_ENABLED"] = "false"

# Override ATR parameters
os.environ["TF_BE_ATR_MULT"] = "{be_mult}"
os.environ["TF_BE_LOCK_ATR_MULT"] = "{be_lock}"
os.environ["TF_S1_ACT_ATR_MULT"] = "{s1_act}"
os.environ["TF_S1_TRAIL_ATR_MULT"] = "{s1_trail}"
os.environ["TF_S2_ACT_ATR_MULT"] = "{s2_act}"
os.environ["TF_S2_TRAIL_ATR_MULT"] = "{s2_trail}"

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
    print("=" * 80)
    print("  ATR-Trailing Stop Parameter Optimization")
    print("=" * 80)
    
    # Define parameter ranges to test
    # Format: (name, be_mult, be_lock, s1_act, s1_trail, s2_act, s2_trail)
    # Key insight: wider thresholds = less aggressive = fewer early exits
    
    test_configs = [
        # Very conservative - minimal trailing
        ("ATR-01: Very Conservative", 1.5, 0.2, 3.0, 1.0, 4.0, 0.8),
        ("ATR-02: Conservative", 1.2, 0.2, 2.5, 0.9, 3.5, 0.7),
        ("ATR-03: Moderate-Conservative", 1.0, 0.2, 2.0, 0.8, 3.0, 0.6),
        
        # Moderate - current best-ish
        ("ATR-04: Moderate-1", 1.0, 0.15, 2.0, 0.7, 3.0, 0.5),
        ("ATR-05: Moderate-2", 1.0, 0.15, 2.5, 0.8, 4.0, 0.6),
        ("ATR-06: Moderate-3", 1.5, 0.2, 3.0, 0.9, 5.0, 0.7),
        
        # Wide thresholds - only BE active
        ("ATR-07: BE-Only", 0.8, 0.1, 99, 99, 99, 99),  # Disable S1/S2
        ("ATR-08: BE+S1 Only", 0.8, 0.1, 2.0, 99, 99, 99),  # Disable S2
        
        # Alternative approach: tight BE, wide S1/S2
        ("ATR-09: Tight BE", 0.5, 0.05, 3.0, 1.0, 5.0, 0.8),
        ("ATR-10: No BE Lock", 99, 0.0, 2.5, 0.8, 4.0, 0.6),
        
        # Super conservative
        ("ATR-11: Super Conservative", 2.0, 0.25, 4.0, 1.2, 6.0, 1.0),
        ("ATR-12: Minimal Intervention", 2.5, 0.3, 5.0, 1.5, 7.0, 1.2),
    ]
    
    results = []
    
    for name, be, be_lock, s1_act, s1_trail, s2_act, s2_trail in test_configs:
        print(f"\nTesting: {name}", flush=True)
        print(f"  Params: BE={be}, Lock={be_lock}, S1={s1_act}/{s1_trail}, S2={s2_act}/{s2_trail}", flush=True)
        
        result = run_backtest_with_atr_params(name, be, be_lock, s1_act, s1_trail, s2_act, s2_trail)
        
        if result:
            results.append(result)
            print(f"  Result: Return={result['return_pct']:+.2f}%, Sharpe={result['sharpe_ratio']:.2f}, "
                  f"Trades={result['total_trades']}, ATR-activations={result.get('atr_trailing_activations', 0)}")
    
    if results:
        # Sort by return
        results.sort(key=lambda x: x['return_pct'], reverse=True)
        
        print("\n" + "=" * 90)
        print("  TOP 5 CONFIGURATIONS BY RETURN")
        print("=" * 90)
        print(f"{'Config':<35} {'Return':>8} {'Sharpe':>8} {'MaxDD':>8} {'Trades':>7} {'PF':>6}")
        print("-" * 90)
        
        for r in results[:5]:
            print(f"{r['feature']:<35} {r['return_pct']:>+7.2f}% {r['sharpe_ratio']:>8.2f} "
                  f"{r['max_drawdown']*100:>7.2f}% {r['total_trades']:>7} {r['profit_factor']:>6.2f}")
        
        # Best config
        best = results[0]
        print("\n" + "=" * 90)
        print("  BEST CONFIGURATION")
        print("=" * 90)
        print(f"  Name: {best['feature']}")
        print(f"  Return: {best['return_pct']:+.2f}%")
        print(f"  Sharpe: {best['sharpe_ratio']:.2f}")
        print(f"  Max Drawdown: {best['max_drawdown']*100:.2f}%")
        print(f"  Profit Factor: {best['profit_factor']:.2f}")
        print(f"  ATR Activations: {best.get('atr_trailing_activations', 0)}")
        
        # Extract params for this config
        for i, (name, be, be_lock, s1_act, s1_trail, s2_act, s2_trail) in enumerate(test_configs):
            if name in best['feature']:
                print(f"\n  Recommended .env values:")
                print(f"  TF_BE_ATR_MULT={be}")
                print(f"  TF_BE_LOCK_ATR_MULT={be_lock}")
                print(f"  TF_S1_ACT_ATR_MULT={s1_act}")
                print(f"  TF_S1_TRAIL_ATR_MULT={s1_trail}")
                print(f"  TF_S2_ACT_ATR_MULT={s2_act}")
                print(f"  TF_S2_TRAIL_ATR_MULT={s2_trail}")
                break
        
        # Save all results
        df_results = []
        for i, (name, be, be_lock, s1_act, s1_trail, s2_act, s2_trail) in enumerate(test_configs):
            if i < len(results):
                r = results[i]
                df_results.append({
                    'config': name,
                    'be_mult': be,
                    'be_lock': be_lock,
                    's1_act': s1_act,
                    's1_trail': s1_trail,
                    's2_act': s2_act,
                    's2_trail': s2_trail,
                    'return_pct': r['return_pct'],
                    'sharpe_ratio': r['sharpe_ratio'],
                    'max_drawdown': r['max_drawdown'] * 100,
                    'total_trades': r['total_trades'],
                    'profit_factor': r['profit_factor'],
                    'atr_activations': r.get('atr_trailing_activations', 0),
                })
        
        import pandas as pd
        df = pd.DataFrame(df_results)
        df.to_csv('atr_optimization_results.csv', index=False)
        print(f"\n  Full results saved to: atr_optimization_results.csv")


if __name__ == "__main__":
    main()
