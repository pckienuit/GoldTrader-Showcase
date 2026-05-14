"""
BacktestEngine — Same signal code path as live bot.

Key design principles:
  1. SpreadModel  — recorded profile → bar×1.5 → session fallback
  2. SlippageModel — session-aware random distribution (not fixed)
  3. VetoFilter   — uses bar spread ×1.5 (bar spread = minimum observed)
  4. NO news/macro HTTP calls — use pre-loaded calendar or skip
  5. Same quant_math → fuzzy_brain → cluster_engine path

Trade lifecycle:
  OPEN  : market price + slippage + spread/2 (crossing spread at entry)
  CLOSE : SL/TP hit detected bar-by-bar, or trailing adjusted price
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pandas as pd

from quant_math import compute_fuzzy_inputs, compute_cluster_inputs, atr
from fuzzy_brain import infer_from_dict as fuzzy_infer
from cluster_engine import infer_from_dict as cluster_infer, is_strong_cluster
from veto_filter import VetoFilter
from risk_manager import select_risk_pct
from account_adapter import AccountAdapter
from config import (
    SYMBOL,
    SL_ATR_MULTIPLIER, TP_RR_MIN, TP_RR_MAX,
    MIN_FUZZY_CONFIDENCE, MIN_CLUSTER_SCORE,
    RISK_NORMAL_PCT, CONSECUTIVE_LOSS_THRESHOLD,
    DD_HIGH_PCT, STRONG_CLUSTER_MIN_HITS,
    SPREAD_SESSION_FALLBACKS,
)
from utils import get_session

logger = logging.getLogger(__name__)


# ─── Models ───────────────────────────────────────────────────────────────────

class SpreadModel:
    """
    Priority 1: recorded spread profile (CSV from scripts/record_spread.py)
    Priority 2: bar spread column × 1.5   ← min→avg adjustment
    Priority 3: session fallback (hardcoded conservative values)
    """

    def __init__(self, spread_profile: Optional[pd.DataFrame] = None):
        self._profile = spread_profile  # indexed by hour, session

    def get_spread(self, bar: pd.Series, hour_utc: int) -> float:
        """Return estimated spread in points for this bar."""
        # P1: recorded profile
        if self._profile is not None:
            session = get_session(hour_utc)
            if session in self._profile.index:
                return float(self._profile.loc[session, "p50"])

        # P2: bar spread column (×1.5)
        if "spread" in bar and pd.notna(bar["spread"]) and bar["spread"] > 0:
            return float(bar["spread"]) * 1.5

        # P3: session fallback
        session = get_session(hour_utc)
        return float(SPREAD_SESSION_FALLBACKS.get(session, 35))


class SlippageModel:
    """
    Session-aware slippage distribution.
    Overlap hours (13-17 UTC): wider range (more volatile fills).
    Other hours: tighter range.
    """

    def get_slippage(self, hour_utc: int) -> float:
        """Return slippage in price units (e.g. 0.03 USD for gold)."""
        if 13 <= hour_utc < 17:
            return random.uniform(0.02, 0.06)
        return random.uniform(0.01, 0.03)


# ─── Trade record ─────────────────────────────────────────────────────────────

@dataclass
class BacktestTrade:
    entry_time: datetime
    exit_time:  Optional[datetime]
    direction:  str           # "LONG" | "SHORT"
    lot:        float
    entry_price: float
    sl_price:   float
    tp_price:   float
    exit_price: Optional[float] = None
    pnl:        float = 0.0
    pnl_pct:    float = 0.0   # pnl / risk amount
    close_reason: str = ""    # "TP" | "SL" | "END_OF_DATA"
    risk_tier:  str = "NORMAL"
    spread_pts: float = 0.0
    slippage:   float = 0.0

    @property
    def is_win(self) -> bool:
        return self.pnl > 0


# ─── Engine ───────────────────────────────────────────────────────────────────

class BacktestEngine:
    """
    Simulates the GoldTrader5 signal pipeline on historical OHLCV bars.

    Args:
        df_m30:          M30 OHLCV DataFrame
        df_h1:           H1 OHLCV DataFrame (for ensemble vol input)
        adapter:         AccountAdapter with symbol params
        initial_balance: Starting account balance
        spread_profile:  Optional recorded spread profile DataFrame
        fixed_risk_pct:  If set, use this fixed risk % (bypass risk tiers).
                         Useful for measuring raw signal quality without
                         the death-spiral where DD → tiny risk → lot skip.
    """

    def __init__(
        self,
        df_m30: pd.DataFrame,
        df_h1: pd.DataFrame,
        adapter: AccountAdapter,
        initial_balance: float = 2000.0,
        spread_profile: Optional[pd.DataFrame] = None,
        fixed_risk_pct: Optional[float] = None,
    ):
        self.df_m30     = df_m30.reset_index(drop=True)
        self.df_h1      = df_h1.reset_index(drop=True)
        self.adapter    = adapter
        self.balance    = initial_balance
        self.initial_balance = initial_balance
        self.equity_peak = initial_balance

        self.spread_model   = SpreadModel(spread_profile)
        self.slippage_model = SlippageModel()
        self.veto           = VetoFilter()
        self.fixed_risk_pct = fixed_risk_pct

        # State
        self._position: Optional[BacktestTrade] = None
        self._consecutive_losses = 0
        self._drawdown_pct = 0.0
        self.trades: list[BacktestTrade] = []

        # Pre-compute H1 timestamps ONCE (avoids O(n*m) in _align_h1)
        self._h1_timestamps = self._precompute_timestamps(self.df_h1)

    @staticmethod
    def _precompute_timestamps(df: pd.DataFrame) -> np.ndarray:
        """Convert 'time' column to float64 timestamps for fast comparison."""
        times = pd.to_datetime(df["time"])
        return times.values.astype("datetime64[s]").astype(np.float64)

    def run(self) -> list[BacktestTrade]:
        """
        Iterate bars. For each bar:
          1. Check if existing position hits SL/TP
          2. On new M30 close: run signal pipeline
        Returns list of closed BacktestTrade records.
        """
        n = len(self.df_m30)
        MIN_BARS = 200

        # Pre-compute M30 timestamps too
        m30_timestamps = self._precompute_timestamps(self.df_m30)

        for i in range(MIN_BARS, n):
            bar = self.df_m30.iloc[i]
            hour_utc = _bar_hour(bar)

            # ── 1. Close check ───────────────────────────────────────────────
            if self._position is not None:
                closed = self._check_close(bar, i)
                if closed:
                    self._on_trade_closed(closed)

            # ── 2. Signal pipeline ───────────────────────────────────────────
            if self._position is None:
                df_slice_m30 = self.df_m30.iloc[max(0, i - 200): i + 1]
                bar_ts = m30_timestamps[i]

                # Fast H1 alignment: binary search on pre-computed timestamps
                h1_idx = np.searchsorted(self._h1_timestamps, bar_ts, side="right")
                if h1_idx < 50:
                    continue
                df_slice_h1 = self.df_h1.iloc[max(0, h1_idx - 200): h1_idx]
                if len(df_slice_h1) < 50:
                    continue

                self._run_signal(bar, df_slice_m30, df_slice_h1, i, hour_utc)

        # Close any open position at end of data
        if self._position is not None:
            last_bar = self.df_m30.iloc[-1]
            self._position.exit_price = float(last_bar["close"])
            self._position.exit_time = _bar_time(last_bar)
            self._position.close_reason = "END_OF_DATA"
            self._position.pnl = self._calc_pnl(self._position)
            self.trades.append(self._position)
            self._position = None

        logger.info("Backtest complete: %d trades", len(self.trades))
        return self.trades

    def _run_signal(
        self,
        bar: pd.Series,
        df_m30: pd.DataFrame,
        df_h1: pd.DataFrame,
        bar_idx: int,
        hour_utc: int,
    ) -> None:
        """Run full signal pipeline on the closed bar."""
        # Spread & veto
        spread_pts = self.spread_model.get_spread(bar, hour_utc)
        self.veto.record_spread(spread_pts, hour_utc)
        can_trade, _ = self.veto.check_bar(
            bar_spread_points=spread_pts, hour_utc=hour_utc
        )
        if not can_trade:
            return

        # Median spread estimate for tick quality
        median_spread = spread_pts

        # Quant inputs
        try:
            fuzzy_inputs   = compute_fuzzy_inputs(df_m30, df_h1, spread_pts, median_spread)
            cluster_inputs = compute_cluster_inputs(df_m30)
        except Exception as exc:
            logger.debug("Quant error at bar %d: %s", bar_idx, exc)
            return

        # Fuzzy brain
        fuzzy_score, fuzzy_conf = fuzzy_infer(fuzzy_inputs)

        # Cluster engine
        cluster_result = cluster_infer(cluster_inputs)
        cluster_dir    = cluster_result.direction
        cluster_score  = cluster_result.score

        # Decision gate
        if fuzzy_conf < MIN_FUZZY_CONFIDENCE:
            return
        if abs(cluster_score) < MIN_CLUSTER_SCORE:
            return
        if cluster_dir == "FLAT":
            return

        # ATR
        atr_arr   = atr(df_m30["high"], df_m30["low"], df_m30["close"])
        valid_atr = atr_arr[~np.isnan(atr_arr)]
        if len(valid_atr) == 0:
            return
        atr_val = float(valid_atr[-1])
        sl_dist  = atr_val * SL_ATR_MULTIPLIER
        rr       = TP_RR_MIN + (TP_RR_MAX - TP_RR_MIN) * abs(cluster_score)

        # Risk sizing
        if self.fixed_risk_pct is not None:
            risk_pct = self.fixed_risk_pct
            tier = "FIXED"
        else:
            risk_pct, tier = select_risk_pct(
                self._consecutive_losses, self._drawdown_pct,
                cluster_result.bullish_hits, cluster_result.bearish_hits,
            )
        lot = self.adapter.calculate_lot(self.balance, sl_dist, risk_pct)
        if lot == 0.0:
            return

        # Entry price with slippage (fill on next bar open)
        slippage = self.slippage_model.get_slippage(hour_utc)
        next_idx = bar_idx + 1
        if next_idx >= len(self.df_m30):
            return
        next_open = float(self.df_m30.iloc[next_idx]["open"])

        if cluster_dir == "LONG":
            entry = next_open + slippage + spread_pts * self.adapter.point / 2
            sl    = self.adapter.normalize_price(entry - sl_dist)
            tp    = self.adapter.normalize_price(entry + sl_dist * rr)
        else:
            entry = next_open - slippage - spread_pts * self.adapter.point / 2
            sl    = self.adapter.normalize_price(entry + sl_dist)
            tp    = self.adapter.normalize_price(entry - sl_dist * rr)

        self._position = BacktestTrade(
            entry_time=_bar_time(bar),
            exit_time=None,
            direction=cluster_dir,
            lot=lot,
            entry_price=entry,
            sl_price=sl,
            tp_price=tp,
            risk_tier=tier,
            spread_pts=spread_pts,
            slippage=slippage,
        )

    def _check_close(self, bar: pd.Series, bar_idx: int) -> Optional[BacktestTrade]:
        """
        Check if the current bar hits SL or TP.
        Uses bar high/low for detection (conservative: SL wins if both hit).
        """
        pos   = self._position
        high  = float(bar["high"])
        low   = float(bar["low"])

        hit_sl = hit_tp = False

        if pos.direction == "LONG":
            hit_sl = low  <= pos.sl_price
            hit_tp = high >= pos.tp_price
        else:
            hit_sl = high >= pos.sl_price
            hit_tp = low  <= pos.tp_price

        if not (hit_sl or hit_tp):
            return None

        # If both hit same bar: SL wins (conservative)
        if hit_sl and hit_tp:
            hit_tp = False

        close_price = pos.sl_price if hit_sl else pos.tp_price
        close_reason = "SL" if hit_sl else "TP"

        pos.exit_price  = close_price
        pos.exit_time   = _bar_time(bar)
        pos.close_reason = close_reason
        pos.pnl = self._calc_pnl(pos)

        self._position = None
        return pos

    def _calc_pnl(self, trade: BacktestTrade) -> float:
        """PnL in account currency."""
        if trade.exit_price is None:
            return 0.0
        price_diff = (
            trade.exit_price - trade.entry_price
            if trade.direction == "LONG"
            else trade.entry_price - trade.exit_price
        )
        tick_count = price_diff / self.adapter.tick_size
        return round(tick_count * self.adapter.tick_value * trade.lot, 2)

    def _on_trade_closed(self, trade: BacktestTrade) -> None:
        self.trades.append(trade)
        self.balance += trade.pnl

        # Update equity peak and drawdown relative to initial_balance
        self.equity_peak = max(self.equity_peak, self.balance)
        if self.equity_peak > 0:
            self._drawdown_pct = (self.equity_peak - self.balance) / self.equity_peak

        # Consecutive losses
        if trade.pnl <= 0:
            self._consecutive_losses += 1
        else:
            self._consecutive_losses = 0

        logger.debug(
            "BT trade: %s %s pnl=%.2f bal=%.2f",
            trade.direction, trade.close_reason, trade.pnl, self.balance,
        )


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _bar_time(bar: pd.Series) -> datetime:
    t = bar.get("time")
    if isinstance(t, (int, float)):
        return datetime.fromtimestamp(t, tz=timezone.utc)
    if hasattr(t, "to_pydatetime"):
        return t.to_pydatetime().replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _bar_hour(bar: pd.Series) -> int:
    return _bar_time(bar).hour
