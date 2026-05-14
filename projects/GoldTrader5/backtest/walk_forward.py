"""
WalkForwardValidator — IS/OOS rolling windows.

Spec (from implementation_plan.md §9):
  MIN_MONTHS    = 6        minimum data required
  RECOMMENDED   = 12
  WINDOWS       = 5        rolling windows
  IS_RATIO      = 0.7      70% in-sample, 30% OOS
  MIN_OOS_TRADES = 80      each OOS window must have >= 80 trades

Aggregation: CONCAT all OOS trades (not average per-window) for statistically
correct aggregate metrics. Per-window breakdown kept for diagnostics.

Targets: OOS aggregate PF > 1.2, WR > 55%, MaxDD < 15%.
         Worst window PF > 0.8 (no single window catastrophic).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from backtest.engine import BacktestEngine, BacktestTrade
from backtest.report import Metrics, compute_metrics, BacktestReport
from account_adapter import AccountAdapter

logger = logging.getLogger(__name__)


# ─── Config ───────────────────────────────────────────────────────────────────

class WalkForwardConfig:
    MIN_MONTHS:    int   = 6
    WINDOWS:       int   = 5
    IS_RATIO:      float = 0.7
    MIN_OOS_TRADES: int  = 80


# ─── Results ─────────────────────────────────────────────────────────────────

@dataclass
class WindowResult:
    window_idx:  int
    is_start:    datetime
    is_end:      datetime
    oos_start:   datetime
    oos_end:     datetime
    oos_trades:  int
    metrics:     Metrics
    adequate:    bool     # oos_trades >= MIN_OOS_TRADES


@dataclass
class WalkForwardResult:
    aggregate:            Metrics
    per_window:           list[WindowResult]
    worst_window_pf:      float
    worst_window_dd:      float
    total_oos_trades:     int
    all_oos_trades:       list[BacktestTrade]
    passes_all_targets:   bool

    def print_summary(self) -> None:
        print("\n" + "=" * 60)
        print("WALK-FORWARD VALIDATION RESULT")
        print("=" * 60)
        print(f"OOS Windows   : {len(self.per_window)}")
        print(f"Total OOS Trades: {self.total_oos_trades}")
        print(f"\nAggregate (all OOS):")
        print(f"  {self.aggregate.summary_line()}")
        print(f"\nWorst Window  : PF={self.worst_window_pf:.2f}  DD={self.worst_window_dd:.1%}")
        print(f"\nPer-Window:")
        for w in self.per_window:
            status = "[OK]" if w.adequate else "[LOW]"
            print(
                f"  [{status}W{w.window_idx}] OOS {w.oos_start.date()}->{w.oos_end.date()} "
                f"Trades={w.oos_trades} PF={w.metrics.profit_factor:.2f} "
                f"WR={w.metrics.win_rate:.1%} DD={w.metrics.max_drawdown:.1%}"
            )
        verdict = "[PASS]" if self.passes_all_targets else "[FAIL]"
        print(f"\nVerdict: {verdict}")
        print("=" * 60)


# ─── Validator ────────────────────────────────────────────────────────────────

class WalkForwardValidator:
    """
    Runs 5 rolling IS/OOS windows over the provided OHLCV data.

    Usage:
        validator = WalkForwardValidator(df_m30, df_h1, adapter)
        result = validator.run()
        result.print_summary()
    """

    def __init__(
        self,
        df_m30: pd.DataFrame,
        df_h1:  pd.DataFrame,
        adapter: AccountAdapter,
        initial_balance: float = 2000.0,
        config: Optional[WalkForwardConfig] = None,
        fixed_risk_pct: Optional[float] = None,
    ):
        self.df_m30 = df_m30.reset_index(drop=True)
        self.df_h1  = df_h1.reset_index(drop=True)
        self.adapter = adapter
        self.initial_balance = initial_balance
        self.cfg = config or WalkForwardConfig()
        self.fixed_risk_pct = fixed_risk_pct

    def run(self) -> WalkForwardResult:
        """
        Execute walk-forward validation.
        Returns WalkForwardResult with aggregate and per-window breakdown.
        """
        windows = self._generate_windows()
        if not windows:
            raise ValueError(
                f"Not enough data for {self.cfg.WINDOWS} walk-forward windows. "
                f"Need at least {self.cfg.MIN_MONTHS} months of M30 bars."
            )

        all_oos_trades: list[BacktestTrade] = []
        per_window: list[WindowResult] = []

        for idx, (is_df_m30, is_df_h1, oos_df_m30, oos_df_h1,
                   is_start, is_end, oos_start, oos_end) in enumerate(windows, 1):

            logger.info(
                "Window %d/%d: IS=%s->%s OOS=%s->%s",
                idx, len(windows),
                is_start.date(), is_end.date(),
                oos_start.date(), oos_end.date(),
            )

            # Run OOS window
            engine = BacktestEngine(
                df_m30=oos_df_m30,
                df_h1=oos_df_h1,
                adapter=self.adapter,
                initial_balance=self.initial_balance,
                fixed_risk_pct=self.fixed_risk_pct,
            )
            oos_trades = engine.run()
            metrics    = compute_metrics(oos_trades, initial_balance=self.initial_balance)
            adequate   = len(oos_trades) >= self.cfg.MIN_OOS_TRADES

            if not adequate:
                logger.warning(
                    "Window %d: only %d OOS trades (min %d). "
                    "Consider more data or lower thresholds.",
                    idx, len(oos_trades), self.cfg.MIN_OOS_TRADES,
                )

            per_window.append(WindowResult(
                window_idx=idx,
                is_start=is_start, is_end=is_end,
                oos_start=oos_start, oos_end=oos_end,
                oos_trades=len(oos_trades),
                metrics=metrics,
                adequate=adequate,
            ))

            all_oos_trades.extend(oos_trades)  # CONCAT, not average

        # Aggregate from ALL OOS trades (statistically correct)
        aggregate = compute_metrics(all_oos_trades, initial_balance=self.initial_balance)

        worst_pf = min(w.metrics.profit_factor for w in per_window)
        worst_dd = max(w.metrics.max_drawdown  for w in per_window)

        # Targets: aggregate + worst window PF > 0.8
        passes = (
            aggregate.passes_all()
            and worst_pf > 0.8
        )

        result = WalkForwardResult(
            aggregate=aggregate,
            per_window=per_window,
            worst_window_pf=worst_pf,
            worst_window_dd=worst_dd,
            total_oos_trades=len(all_oos_trades),
            all_oos_trades=all_oos_trades,
            passes_all_targets=passes,
        )

        result.print_summary()
        return result

    def _generate_windows(self) -> list[tuple]:
        """
        Generate WINDOWS rolling (IS, OOS) splits.
        Returns list of (is_m30, is_h1, oos_m30, oos_h1, is_start, is_end, oos_start, oos_end).
        """
        df = self.df_m30
        if len(df) == 0:
            return []

        # Extract timestamps as pd.Timestamp for reliable arithmetic
        times = pd.to_datetime(
            df.apply(lambda r: _row_timestamp(r), axis=1).values
        )
        total_start = times[0]
        total_end   = times[-1]
        total_seconds = (total_end - total_start).total_seconds()

        # Check minimum data
        min_seconds = self.cfg.MIN_MONTHS * 30 * 24 * 3600
        if total_seconds < min_seconds:
            logger.warning(
                "Only %.1f months of data, minimum is %d",
                total_seconds / (30 * 24 * 3600), self.cfg.MIN_MONTHS,
            )

        # Each window = total / WINDOWS  (sliding, non-overlapping OOS)
        window_seconds = total_seconds / self.cfg.WINDOWS
        windows = []

        for i in range(1, self.cfg.WINDOWS + 1):   # start from 1: skip window with no IS
            window_fraction_end   = i / self.cfg.WINDOWS
            window_fraction_start = (i - 1) / self.cfg.WINDOWS
            oos_start_ts = total_start + pd.Timedelta(seconds=total_seconds * window_fraction_start)
            oos_end_ts   = total_start + pd.Timedelta(seconds=total_seconds * window_fraction_end)
            is_start_ts  = total_start
            is_end_ts    = oos_start_ts

            if is_start_ts >= is_end_ts:
                continue

            # Slice DataFrames using pd.Timestamp comparison
            is_mask  = (times >= is_start_ts)  & (times <  oos_start_ts)
            oos_mask = (times >= oos_start_ts) & (times <  oos_end_ts)

            is_df  = df[is_mask].reset_index(drop=True)
            oos_df = df[oos_mask].reset_index(drop=True)

            if len(oos_df) == 0:
                continue

            h1_times = pd.to_datetime(
                self.df_h1.apply(lambda r: _row_timestamp(r), axis=1).values
            )
            is_h1_mask  = (h1_times >= is_start_ts)  & (h1_times <  oos_start_ts)
            oos_h1_mask = (h1_times >= oos_start_ts) & (h1_times <  oos_end_ts)

            is_h1  = self.df_h1[is_h1_mask].reset_index(drop=True)
            oos_h1 = self.df_h1[oos_h1_mask].reset_index(drop=True)

            windows.append((
                is_df, is_h1, oos_df, oos_h1,
                is_start_ts, is_end_ts, oos_start_ts, oos_end_ts,
            ))

        return windows


def _row_timestamp(row: pd.Series) -> datetime:
    t = row.get("time")
    if isinstance(t, (int, float)):
        return datetime.fromtimestamp(t, tz=timezone.utc)
    if hasattr(t, "to_pydatetime"):
        return t.to_pydatetime().replace(tzinfo=timezone.utc)
    if isinstance(t, datetime):
        return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t
    return datetime.now(timezone.utc)
