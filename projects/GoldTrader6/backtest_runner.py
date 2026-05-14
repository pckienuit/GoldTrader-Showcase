"""
Backtest Runner for GoldTrader6 New Features.

This script runs isolated backtests for each Phase 1-4 feature.
Each backtest runs in a subprocess with specific environment variables.

Usage:
    python backtest_runner.py
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).parent
RESULTS_FILE = BASE_DIR / "backtest_temp_result.json"


def run_single_backtest(
    feature_name: str,
    use_atr_trailing: bool = False,
    use_trailing_lot: bool = False,
    use_near_fill: bool = False,
    use_session_tuning: bool = False,
    use_profit_lock: bool = False,
) -> Optional[Dict]:
    """Run backtest in subprocess with env vars set before module import."""
    
    # Build the subprocess script
    script = f'''
import sys
sys.path.insert(0, r"{BASE_DIR}")

# Set environment variables BEFORE importing config
import os
_env_tt = "true" if {use_atr_trailing} else "false"
_env_tl = "true" if {use_trailing_lot} else "false"
_env_nf = "true" if {use_near_fill} else "false"
_env_st = "true" if {use_session_tuning} else "false"
_env_pl = "true" if {use_profit_lock} else "false"
os.environ["TF_TRAILING_ATR_BASED"] = _env_tt
os.environ["TRAILING_LOT_ENABLED"] = _env_tl
os.environ["NEAR_FILL_ENABLED"] = _env_nf
os.environ["SESSION_TUNING_ENABLED"] = _env_st
os.environ["PROFIT_LOCK_ENABLED"] = _env_pl

# Reload config module to pick up new env vars
import importlib
import config
importlib.reload(config)
from config import *

# Now import and run backtest
from backtest_isolated import run_backtest_isolated

result = run_backtest_isolated("{feature_name}")

# Save result to temp file
import json
with open(r"{RESULTS_FILE}", "w") as f:
    json.dump(result, f)
print("DONE")
'''

    # Run subprocess
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=str(BASE_DIR),
    )

    if result.returncode != 0:
        print(f"    Error: {result.stderr[:500]}")
        return None

    # Read result from temp file
    if RESULTS_FILE.exists():
        with open(RESULTS_FILE, "r") as f:
            data = json.load(f)
        RESULTS_FILE.unlink()  # Clean up
        return data

    return None


def main():
    print("=" * 80)
    print("  GoldTrader6 - Feature Backtest Suite")
    print("=" * 80)
    print(f"  Data: xauusd_m5.csv | Initial Balance: $10,000.00")
    print("=" * 80)

    # Test cases: (name, use_atr, use_trail_lot, use_near, use_session, use_plock)
    test_cases = [
        ("BASELINE (no new features)", False, False, False, False, False),
        ("Phase2: ATR-Trailing Stop", True, False, False, False, False),
        ("Phase2: Trailing Lot", False, True, False, False, False),
        ("Phase2: Both (ATR-T + Trailing Lot)", True, True, False, False, False),
        ("Phase3: Near-Fill Mechanism", False, False, True, False, False),
        ("Phase3: Profit Lock", False, False, False, False, True),
        ("Phase3: Near-Fill + Profit Lock", False, False, True, False, True),
        ("Phase4: Session Tuning", False, False, False, True, False),
        ("ALL: Full Feature Set", True, True, True, True, True),
    ]

    results = []

    for name, use_atr, use_trail, use_near, use_sess, use_plock in test_cases:
        print(f"\n>>> Running: {name}...", flush=True)
        
        result = run_single_backtest(
            name, use_atr, use_trail, use_near, use_sess, use_plock
        )
        
        if result:
            results.append(result)
            _print_metrics(result)
        else:
            print(f"    [FAILED]")

    if results:
        print_comparison(results)
        export_csv(results)

    print("\n\nBacktest complete!")


def _print_metrics(m: Dict) -> None:
    print(f"\n  {'-' * 50}")
    print(f"  {m['feature']}")
    print(f"  {'-' * 50}")
    print(f"  Final Balance   : ${m['final_balance']:>12,.2f}")
    print(f"  Net P&L         : ${m['net_pnl']:>+12,.2f}")
    print(f"  Return          : {m['return_pct']:>+11.2f}%")
    print(f"  Total Trades    : {m['total_trades']:>12}")
    print(f"  Win Rate        : {m['win_rate'] * 100:>11.2f}%")
    print(f"  Max Drawdown    : {m['max_drawdown'] * 100:>11.2f}%")
    print(f"  Sharpe Ratio   : {m['sharpe_ratio']:>12.2f}")
    print(f"  Profit Factor  : {m['profit_factor']:>12.2f}")
    
    if m.get('atr_trailing_activations', 0) > 0:
        print(f"  ATR Trailing   : {m['atr_trailing_activations']:>12} activations")
    if m.get('trailing_lot_increases', 0) > 0:
        print(f"  Trailing Lot   : {m['trailing_lot_increases']:>12} increases")
    if m.get('near_fill_cancellations', 0) > 0:
        print(f"  Near-Fill Canc.: {m['near_fill_cancellations']:>12}")
    if m.get('session_adjustments', 0) > 0:
        print(f"  Session Adj.   : {m['session_adjustments']:>12}")


def print_comparison(results: List[Dict]) -> None:
    if not results:
        return

    baseline = results[0]

    print("\n" + "=" * 105)
    print("  COMPARISON TABLE")
    print("=" * 105)
    print(f"{'Feature':<45} {'Return %':>10} {'Trades':>7} {'WinRate%':>8} {'MaxDD%':>7} {'Sharpe':>8} {'Delta P&L':>12}")
    print("-" * 105)

    for m in results:
        delta = m['net_pnl'] - baseline['net_pnl']
        delta_str = f"${delta:+,.0f}" if m != baseline else "---"

        print(
            f"{m['feature']:<45} "
            f"{m['return_pct']:>+9.2f}% "
            f"{m['total_trades']:>7} "
            f"{m['win_rate'] * 100:>7.1f}% "
            f"{m['max_drawdown'] * 100:>6.2f}% "
            f"{m['sharpe_ratio']:>8.2f} "
            f"{delta_str:>12}"
        )

    print("=" * 105)

    print("\n  SUMMARY:")
    best_return = max(results, key=lambda x: x['return_pct'])
    best_sharpe = max(results, key=lambda x: x['sharpe_ratio'])

    print(f"  * Best Return  : {best_return['feature']} ({best_return['return_pct']:+.2f}%)")
    print(f"  * Best Sharpe  : {best_sharpe['feature']} ({best_sharpe['sharpe_ratio']:.2f})")

    if len(results) > 1:
        most_improved = max(results[1:], key=lambda x: x['net_pnl'] - baseline['net_pnl'])
        delta = most_improved['net_pnl'] - baseline['net_pnl']
        print(f"  * Most Improved: {most_improved['feature']} ({delta:+.0f} vs baseline)")


def export_csv(results: List[Dict], output_path: str = "backtest_results.csv") -> None:
    import pandas as pd
    
    if not results:
        return

    df = pd.DataFrame(results)
    cols = [
        "feature", "initial_balance", "final_balance", "net_pnl", "return_pct",
        "total_trades", "wins", "losses", "win_rate", "max_drawdown", "sharpe_ratio", "profit_factor",
        "atr_trailing_activations", "trailing_lot_increases", "near_fill_cancellations",
        "session_adjustments",
    ]
    df = df[[c for c in cols if c in df.columns]]
    df.to_csv(output_path, index=False, float_format="%.4f")
    print(f"\n  Results exported to: {output_path}")


if __name__ == "__main__":
    main()
