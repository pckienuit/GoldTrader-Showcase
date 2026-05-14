"""
MS-FQTS Backtest Report Generator — v1.0
Consumes TradeRecord list from BacktestEngine and produces:
    1. Console summary table
    2. trades.csv  — per-trade detail
    3. equity.csv  — equity curve time-series
"""
from __future__ import annotations

import csv
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from backtest.engine import BacktestConfig, TradeRecord

logger = logging.getLogger(__name__)


# ─── Metrics Calculator ───────────────────────────────────────────────────────

def compute_metrics(
    trades: list[TradeRecord],
    initial_balance: float,
    equity_curve: list[tuple[datetime, float]],
) -> dict:
    """Compute all performance metrics from closed trades."""
    if not trades:
        return {}

    profits = [t.profit for t in trades]
    wins = [p for p in profits if p > 0]
    losses = [p for p in profits if p <= 0]

    gross_profit = sum(wins) if wins else 0.0
    gross_loss = abs(sum(losses)) if losses else 0.0

    final_balance = initial_balance + sum(profits)

    # Win rate
    win_rate = len(wins) / len(trades) * 100

    # Profit factor
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")

    # Max drawdown
    max_dd = _max_drawdown(equity_curve, initial_balance)

    # Sharpe ratio (simplified daily)
    sharpe = _sharpe_ratio(equity_curve)

    # Close reason breakdown
    by_reason = {}
    for t in trades:
        by_reason[t.close_reason] = by_reason.get(t.close_reason, 0) + 1

    # Trailing effectiveness
    be_count = sum(1 for t in trades if t.breakeven_applied)
    trail_count = sum(t.trail_count for t in trades)
    avg_trails = trail_count / len(trades)

    return {
        "total_trades": len(trades),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round(win_rate, 1),
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "net_profit": round(gross_profit - gross_loss, 2),
        "profit_factor": round(profit_factor, 2),
        "initial_balance": round(initial_balance, 2),
        "final_balance": round(final_balance, 2),
        "return_pct": round((final_balance - initial_balance) / initial_balance * 100, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe_ratio": round(sharpe, 2),
        "avg_profit_per_trade": round(sum(profits) / len(trades), 2),
        "avg_win": round(sum(wins) / len(wins), 2) if wins else 0.0,
        "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0.0,
        "close_reasons": by_reason,
        "breakeven_applied_count": be_count,
        "breakeven_rate_pct": round(be_count / len(trades) * 100, 1),
        "total_trail_adjustments": trail_count,
        "avg_trail_adjustments_per_trade": round(avg_trails, 1),
    }


def _max_drawdown(equity_curve: list[tuple[datetime, float]], initial: float) -> float:
    """Peak-to-trough drawdown as % of peak."""
    if not equity_curve:
        return 0.0
    values = [v for _, v in equity_curve]
    peak = initial
    max_dd = 0.0
    for v in values:
        if v > peak:
            peak = v
        dd = (peak - v) / peak * 100
        if dd > max_dd:
            max_dd = dd
    return max_dd


def _sharpe_ratio(equity_curve: list[tuple[datetime, float]]) -> float:
    """Simplified Sharpe from equity returns (annualised ≈ sqrt(252))."""
    if len(equity_curve) < 2:
        return 0.0
    values = [v for _, v in equity_curve]
    returns = [(values[i] - values[i - 1]) / values[i - 1] for i in range(1, len(values))]
    if not returns:
        return 0.0
    mean_r = sum(returns) / len(returns)
    variance = sum((r - mean_r) ** 2 for r in returns) / len(returns)
    std_r = variance ** 0.5
    if std_r == 0:
        return 0.0
    return (mean_r / std_r) * (252 ** 0.5)


# ─── Report Printer ───────────────────────────────────────────────────────────

def print_report(metrics: dict):
    """Pretty-print summary to console."""
    sep = "=" * 60
    print(f"\n{sep}")
    print("  MS-FQTS BACKTEST REPORT")
    print(sep)
    print(f"  {'Total Trades':<35} {metrics['total_trades']}")
    print(f"  {'Win Rate':<35} {metrics['win_rate_pct']}%  "
          f"({metrics['winning_trades']}W / {metrics['losing_trades']}L)")
    print(f"  {'Net Profit':<35} ${metrics['net_profit']:+.2f}")
    print(f"  {'Profit Factor':<35} {metrics['profit_factor']}")
    print(f"  {'Return':<35} {metrics['return_pct']:+.2f}%")
    print(f"  {'Max Drawdown':<35} {metrics['max_drawdown_pct']}%")
    print(f"  {'Sharpe Ratio':<35} {metrics['sharpe_ratio']}")
    print(f"  {'Avg Profit/Trade':<35} ${metrics['avg_profit_per_trade']:+.2f}")
    print(f"  {'Avg Win':<35} ${metrics['avg_win']:+.2f}")
    print(f"  {'Avg Loss':<35} ${metrics['avg_loss']:+.2f}")
    print(sep)
    print("  TRAILING STOP EFFECTIVENESS")
    print(f"  {'Breakeven Applied':<35} {metrics['breakeven_applied_count']} trades "
          f"({metrics['breakeven_rate_pct']}%)")
    print(f"  {'Total Trail Adjustments':<35} {metrics['total_trail_adjustments']}")
    print(f"  {'Avg Trails per Trade':<35} {metrics['avg_trail_adjustments_per_trade']}")
    print(sep)
    print("  CLOSE REASONS")
    for reason, count in sorted(metrics["close_reasons"].items()):
        pct = count / metrics["total_trades"] * 100
        print(f"  {'  ' + reason:<35} {count} ({pct:.1f}%)")
    print(sep)
    print(f"  Initial Balance: ${metrics['initial_balance']:,.2f}")
    print(f"  Final Balance:   ${metrics['final_balance']:,.2f}")
    print(f"{sep}\n")


# ─── CSV Export ───────────────────────────────────────────────────────────────

def export_trades_csv(
    trades: list[TradeRecord],
    path: Path = Path("backtest_trades.csv"),
):
    """Export per-trade detail to CSV."""
    if not trades:
        logger.warning("No trades to export.")
        return

    fieldnames = [
        "ticket", "type", "open_time", "close_time",
        "price_open", "price_close", "sl_final", "tp",
        "volume", "profit", "close_reason",
        "breakeven_applied", "trail_count",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for t in trades:
            writer.writerow({
                "ticket": t.ticket,
                "type": t.type,
                "open_time": t.open_time.strftime("%Y-%m-%d %H:%M"),
                "close_time": t.close_time.strftime("%Y-%m-%d %H:%M") if t.close_time else "",
                "price_open": round(t.price_open, 2),
                "price_close": round(t.price_close, 2) if t.price_close else "",
                "sl_final": round(t.sl_final, 2),
                "tp": round(t.tp, 2),
                "volume": t.volume,
                "profit": round(t.profit, 2),
                "close_reason": t.close_reason,
                "breakeven_applied": int(t.breakeven_applied),
                "trail_count": t.trail_count,
            })
    logger.info("Trades exported -> %s (%d rows)", path, len(trades))


def export_equity_csv(
    equity_curve: list[tuple[datetime, float]],
    path: Path = Path("backtest_equity.csv"),
):
    """Export equity curve to CSV."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["time", "equity"])
        for ts, equity in equity_curve:
            writer.writerow([ts.strftime("%Y-%m-%d %H:%M"), round(equity, 2)])
    logger.info("Equity curve exported -> %s (%d rows)", path, len(equity_curve))


# ─── Full Report ──────────────────────────────────────────────────────────────

def generate_report(
    trades: list[TradeRecord],
    initial_balance: float,
    equity_curve: list[tuple[datetime, float]],
    output_dir: Path = Path("."),
):
    """Compute metrics, print to console, and export CSVs."""
    metrics = compute_metrics(trades, initial_balance, equity_curve)
    if not metrics:
        print("No trades completed in backtest period.")
        return metrics

    print_report(metrics)
    export_trades_csv(trades, output_dir / "backtest_trades.csv")
    export_equity_csv(equity_curve, output_dir / "backtest_equity.csv")
    return metrics
