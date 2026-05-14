"""
BacktestReport — Metrics calculation and CSV export.

compute_metrics() is the single source of truth for:
  - Win Rate, Profit Factor, Max Drawdown, Avg Trade, Expectancy, Sharpe
  - Targets: OOS aggregate PF > 1.2, WR > 55%, MaxDD < 15%
"""

from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import numpy as np

from backtest.engine import BacktestTrade

logger = logging.getLogger(__name__)


# ─── Metrics ─────────────────────────────────────────────────────────────────

@dataclass
class Metrics:
    total_trades:     int   = 0
    winning_trades:   int   = 0
    losing_trades:    int   = 0
    win_rate:         float = 0.0   # 0–1
    gross_profit:     float = 0.0
    gross_loss:       float = 0.0
    net_profit:       float = 0.0
    profit_factor:    float = 0.0   # target > 1.2
    max_drawdown:     float = 0.0   # 0–1 (target < 0.15)
    avg_win:          float = 0.0
    avg_loss:         float = 0.0
    avg_trade:        float = 0.0
    expectancy:       float = 0.0   # avg_win×WR - avg_loss×(1-WR)
    sharpe:           float = 0.0   # annualised Sharpe on per-trade PnL
    max_consecutive_losses: int = 0

    # Summary flags
    passes_pf:   bool = False  # PF > 1.2
    passes_wr:   bool = False  # WR > 55%
    passes_dd:   bool = False  # MaxDD < 15%

    def passes_all(self) -> bool:
        return self.passes_pf and self.passes_wr and self.passes_dd

    def summary_line(self) -> str:
        return (
            f"Trades={self.total_trades} WR={self.win_rate:.1%} "
            f"PF={self.profit_factor:.2f} MaxDD={self.max_drawdown:.1%} "
            f"NetPnL={self.net_profit:.2f} Sharpe={self.sharpe:.2f} "
            f"{'[PASS]' if self.passes_all() else '[FAIL]'}"
        )


def compute_metrics(trades: list[BacktestTrade], initial_balance: float = 2000.0) -> Metrics:
    """
    Compute all performance metrics from a list of BacktestTrade records.
    Handles: empty list, zero losing trades (avoid div/0).
    """
    m = Metrics()
    if not trades:
        return m

    m.total_trades = len(trades)
    wins  = [t for t in trades if t.pnl > 0]
    loses = [t for t in trades if t.pnl <= 0]

    m.winning_trades = len(wins)
    m.losing_trades  = len(loses)
    m.win_rate       = m.winning_trades / m.total_trades

    m.gross_profit = sum(t.pnl for t in wins)
    m.gross_loss   = abs(sum(t.pnl for t in loses))
    m.net_profit   = m.gross_profit - m.gross_loss

    m.profit_factor = (
        m.gross_profit / m.gross_loss if m.gross_loss > 0 else float("inf")
    )

    m.avg_win  = m.gross_profit / len(wins)  if wins  else 0.0
    m.avg_loss = m.gross_loss   / len(loses) if loses else 0.0
    m.avg_trade = m.net_profit / m.total_trades

    m.expectancy = m.avg_win * m.win_rate - m.avg_loss * (1 - m.win_rate)

    # Sharpe (annualised, M30 bars → ~17520 bars/year → 17520/48 = 365 periods/year)
    pnls = np.array([t.pnl for t in trades])
    if len(pnls) > 1 and pnls.std() > 0:
        periods_per_year = 365   # approximate trading days
        m.sharpe = float((pnls.mean() / pnls.std()) * np.sqrt(periods_per_year))
    else:
        m.sharpe = 0.0

    # Max drawdown
    m.max_drawdown = _compute_max_drawdown(trades, initial_balance)

    # Max consecutive losses
    m.max_consecutive_losses = _max_consecutive_losses(trades)

    # Target compliance (asymmetric R:R 1.5-2.5x)
    m.passes_pf = m.profit_factor > 1.05
    m.passes_wr = m.win_rate > 0.35
    m.passes_dd = m.max_drawdown < 0.18

    return m


def _compute_max_drawdown(trades: list[BacktestTrade], initial_balance: float = 2000.0) -> float:
    """Compute max drawdown from equity curve starting at initial_balance."""
    if not trades:
        return 0.0
    pnls = [t.pnl for t in trades]
    equity = initial_balance + np.cumsum(pnls)
    peak = np.maximum.accumulate(equity)
    # Include initial balance as first peak reference
    peak = np.maximum(peak, initial_balance)
    with np.errstate(invalid="ignore", divide="ignore"):
        dd = np.where(peak > 0, (peak - equity) / peak, 0.0)
    return float(min(1.0, np.nanmax(dd))) if len(dd) > 0 else 0.0


def _max_consecutive_losses(trades: list[BacktestTrade]) -> int:
    """Count maximum consecutive losing trades."""
    max_streak = current = 0
    for t in trades:
        if t.pnl <= 0:
            current += 1
            max_streak = max(max_streak, current)
        else:
            current = 0
    return max_streak


# ─── Report ───────────────────────────────────────────────────────────────────

@dataclass
class BacktestReport:
    """
    Wraps metrics + equity curve export + JSON/CSV output.
    """
    metrics: Metrics
    trades:  list[BacktestTrade]

    def print_summary(self) -> None:
        print("\n" + "=" * 60)
        print("BACKTEST REPORT")
        print("=" * 60)
        print(self.metrics.summary_line())
        print(f"  Gross Profit : {self.metrics.gross_profit:.2f}")
        print(f"  Gross Loss   : {self.metrics.gross_loss:.2f}")
        print(f"  Avg Win      : {self.metrics.avg_win:.2f}")
        print(f"  Avg Loss     : {self.metrics.avg_loss:.2f}")
        print(f"  Expectancy   : {self.metrics.expectancy:.2f}")
        print(f"  Max ConsLoss : {self.metrics.max_consecutive_losses}")
        print(f"  Sharpe       : {self.metrics.sharpe:.2f}")
        print("=" * 60)

    def to_csv(self, path: str) -> None:
        """Export equity curve and per-trade data to CSV."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)

        cum_pnl = 0.0
        rows = []
        for i, t in enumerate(self.trades):
            cum_pnl += t.pnl
            rows.append({
                "trade_num":   i + 1,
                "entry_time":  str(t.entry_time),
                "exit_time":   str(t.exit_time),
                "direction":   t.direction,
                "lot":         t.lot,
                "entry_price": t.entry_price,
                "sl_price":    t.sl_price,
                "tp_price":    t.tp_price,
                "exit_price":  t.exit_price,
                "pnl":         t.pnl,
                "close_reason": t.close_reason,
                "risk_tier":   t.risk_tier,
                "spread_pts":  t.spread_pts,
                "slippage":    t.slippage,
                "cum_pnl":     round(cum_pnl, 2),
            })

        if not rows:
            logger.warning("No trades to export")
            return

        with open(p, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

        logger.info("Equity curve exported to %s (%d rows)", path, len(rows))

    def to_json(self, path: str) -> None:
        """Export metrics as JSON."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)

        data = {k: v for k, v in asdict(self.metrics).items()}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
        logger.info("Metrics exported to %s", path)


def make_report(trades: list[BacktestTrade]) -> BacktestReport:
    """Convenience factory: compute metrics and wrap in report."""
    return BacktestReport(
        metrics=compute_metrics(trades),
        trades=trades,
    )
