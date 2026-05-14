"""Quick comparison script: backtest vs real MT5 trades."""
import logging
import sys
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)-8s | %(name)-20s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)

from backtest import BacktestConfig, BacktestEngine, generate_report

cfg = BacktestConfig(
    start=datetime(2026, 2, 20),
    end=datetime(2026, 3, 26),
    initial_balance=2000.0,
)

engine = BacktestEngine(cfg)
trades = engine.run()
equity = engine.get_equity_curve()

print("\n" + "=" * 110)
print("TRADE-BY-TRADE DETAIL")
print("=" * 110)
print(f"{'#':<4} {'Type':<5} {'Open Time':<18} {'Close Time':<18} {'Entry':>10} {'Exit':>10} {'SL_final':>10} {'TP':>10} {'Lot':>6} {'PnL':>10} {'Reason':<8} {'BE':>3} {'TR':>3}")
print("-" * 110)
for t in trades:
    ot = t.open_time.strftime("%m-%d %H:%M") if t.open_time else ""
    ct = t.close_time.strftime("%m-%d %H:%M") if t.close_time else ""
    print(f"{t.ticket:<4} {t.type:<5} {ot:<18} {ct:<18} {t.price_open:>10.3f} {t.price_close:>10.3f} {t.sl_final:>10.3f} {t.tp:>10.3f} {t.volume:>6.2f} {t.profit:>10.2f} {t.close_reason:<8} {'Y' if t.breakeven_applied else 'N':>3} {t.trail_count:>3}")

march_trades = [t for t in trades if t.open_time >= datetime(2026, 3, 23)]
print(f"\nTRADES Mar 23+: {len(march_trades)}, P&L: ${sum(t.profit for t in march_trades):+.2f}")

generate_report(trades, cfg.initial_balance, equity)
