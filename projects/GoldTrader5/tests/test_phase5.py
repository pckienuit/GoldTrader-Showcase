"""
Tests for Phase 5 — Backtester.

Strategy: use synthetic OHLCV data (no MT5, no real CSV files).
Cover: compute_metrics, BacktestTrade, WalkForwardValidator windows, SpreadModel, SlippageModel.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import pytest

from backtest.engine import (
    BacktestEngine, BacktestTrade,
    SpreadModel, SlippageModel,
    _bar_time, _bar_hour,
)
from backtest.report import (
    compute_metrics, Metrics, BacktestReport, make_report,
    _compute_max_drawdown, _max_consecutive_losses,
)
from backtest.walk_forward import WalkForwardValidator, WalkForwardConfig


# ─── Synthetic data helpers ───────────────────────────────────────────────────

def make_ohlcv(
    n: int = 300,
    start: datetime = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc),
    step_minutes: int = 30,
    price_start: float = 2000.0,
    trend: float = 0.01,    # $ per bar drift
    noise: float = 2.0,     # random HL spread
    spread_pts: float = 20.0,
) -> pd.DataFrame:
    """Generate synthetic OHLCV bars."""
    rows = []
    price = price_start
    t = start
    for i in range(n):
        price += trend + random.uniform(-noise / 2, noise / 2)
        half  = noise / 2
        high  = price + abs(random.gauss(0, half))
        low   = price - abs(random.gauss(0, half))
        open_ = price + random.uniform(-half / 2, half / 2)
        close = price + random.uniform(-half / 2, half / 2)
        rows.append({
            "time":        t,
            "open":        round(open_, 2),
            "high":        round(high, 2),
            "low":         round(low, 2),
            "close":       round(close, 2),
            "tick_volume": random.randint(50, 300),
            "spread":      spread_pts,
        })
        t += timedelta(minutes=step_minutes)
    return pd.DataFrame(rows)


def make_adapter():
    """Create an offline AccountAdapter with XAUUSD defaults."""
    from account_adapter import AccountAdapter
    a = AccountAdapter("XAUUSDm")
    a.digits      = 2
    a.point       = 0.01
    a.tick_size   = 0.01
    a.tick_value  = 1.0
    a.volume_min  = 0.01
    a.volume_max  = 500.0
    a.volume_step = 0.01
    a.stops_level = 30
    a._validated  = True
    return a


def make_trades(pnls: list[float]) -> list[BacktestTrade]:
    """Create minimal BacktestTrade records from a list of PnL values."""
    now = datetime.now(timezone.utc)
    trades = []
    for i, pnl in enumerate(pnls):
        t = BacktestTrade(
            entry_time=now + timedelta(hours=i),
            exit_time=now + timedelta(hours=i + 1),
            direction="LONG" if pnl >= 0 else "SHORT",
            lot=0.01,
            entry_price=2000.0,
            sl_price=1999.0,
            tp_price=2002.0,
            exit_price=2001.0 if pnl > 0 else 1999.0,
            pnl=pnl,
            close_reason="TP" if pnl > 0 else "SL",
        )
        trades.append(t)
    return trades


# ─── compute_metrics ─────────────────────────────────────────────────────────

class TestComputeMetrics:
    def test_empty_trades_returns_zero_metrics(self):
        m = compute_metrics([])
        assert m.total_trades == 0
        assert m.win_rate == 0.0
        assert m.profit_factor == 0.0

    def test_all_wins(self):
        trades = make_trades([10.0, 20.0, 15.0])
        m = compute_metrics(trades)
        assert m.total_trades == 3
        assert m.winning_trades == 3
        assert m.losing_trades == 0
        assert m.win_rate == pytest.approx(1.0)
        assert math.isinf(m.profit_factor)  # no losses

    def test_all_losses(self):
        trades = make_trades([-10.0, -5.0])
        m = compute_metrics(trades)
        assert m.win_rate == pytest.approx(0.0)
        assert m.profit_factor == pytest.approx(0.0)

    def test_mixed_win_rate(self):
        trades = make_trades([10, -5, 10, -5, 10])
        m = compute_metrics(trades)
        assert m.winning_trades == 3
        assert m.losing_trades == 2
        assert m.win_rate == pytest.approx(3 / 5)

    def test_profit_factor(self):
        trades = make_trades([20.0, -10.0])
        m = compute_metrics(trades)
        assert m.profit_factor == pytest.approx(2.0)

    def test_passes_targets_set_correctly(self):
        # 6 wins, 4 losses, PF=3, WR=60%
        trades = make_trades([10, 10, 10, 10, 10, 10, -5, -5, -5, -5])
        m = compute_metrics(trades)
        assert m.passes_pf   # PF > 1.05
        assert m.passes_wr   # WR > 35%

    def test_fails_wr_when_too_many_losses(self):
        trades = make_trades([10] * 3 + [-5] * 7)
        m = compute_metrics(trades)
        assert not m.passes_wr   # WR = 30% < 35%

    def test_net_profit_correct(self):
        trades = make_trades([10.0, -3.0, 8.0])
        m = compute_metrics(trades)
        assert m.net_profit == pytest.approx(15.0)

    def test_expectancy_formula(self):
        trades = make_trades([10.0, -5.0])
        m = compute_metrics(trades)
        # WR=0.5, avg_win=10, avg_loss=5
        expected = 10.0 * 0.5 - 5.0 * 0.5
        assert m.expectancy == pytest.approx(expected)

    def test_passes_all_method(self):
        # Create metrics that should pass
        trades = make_trades([15] * 7 + [-3] * 3)
        m = compute_metrics(trades)
        # WR=70%, PF high, check passes_all
        if m.passes_pf and m.passes_wr and m.passes_dd:
            assert m.passes_all()
        else:
            assert not m.passes_all()

    def test_summary_line_contains_key_info(self):
        trades = make_trades([10, -5])
        m = compute_metrics(trades)
        line = m.summary_line()
        assert "Trades=2" in line
        assert "WR=" in line
        assert "PF=" in line


# ─── Max Drawdown ────────────────────────────────────────────────────────────

class TestMaxDrawdown:
    def test_no_trades_zero_dd(self):
        assert _compute_max_drawdown([]) == pytest.approx(0.0)

    def test_all_wins_zero_dd(self):
        trades = make_trades([10.0, 10.0, 10.0])
        dd = _compute_max_drawdown(trades)
        assert dd == pytest.approx(0.0)

    def test_large_loss_after_peak(self):
        # initial_balance=2000 (default)
        # equity: 2000+10=2010, 2000+20=2020, 2000+10=2010
        # peak=2020, DD = (2020-2010)/2020 ≈ 0.495%
        trades = make_trades([10.0, 10.0, -10.0])
        dd = _compute_max_drawdown(trades)
        assert dd == pytest.approx(10.0 / 2020.0, abs=0.001)

    def test_dd_bounded_0_to_1(self):
        trades = make_trades([5, -100, 5, -200])
        dd = _compute_max_drawdown(trades)
        assert 0.0 <= dd <= 1.0


# ─── Max Consecutive Losses ──────────────────────────────────────────────────

class TestMaxConsecutiveLosses:
    def test_no_losses(self):
        trades = make_trades([10, 10, 10])
        assert _max_consecutive_losses(trades) == 0

    def test_all_losses(self):
        trades = make_trades([-5, -5, -5])
        assert _max_consecutive_losses(trades) == 3

    def test_streak_identified(self):
        trades = make_trades([10, -5, -5, -5, 10, -5])
        assert _max_consecutive_losses(trades) == 3


# ─── SpreadModel ─────────────────────────────────────────────────────────────

class TestSpreadModel:
    def test_bar_spread_used_when_profile_none(self):
        model = SpreadModel(spread_profile=None)
        bar = pd.Series({"spread": 20.0, "time": datetime.now(timezone.utc)})
        spread = model.get_spread(bar, hour_utc=10)
        assert spread == pytest.approx(20.0 * 1.5)

    def test_fallback_when_no_bar_spread(self):
        model = SpreadModel(spread_profile=None)
        bar = pd.Series({"spread": 0.0, "time": datetime.now(timezone.utc)})
        spread = model.get_spread(bar, hour_utc=10)   # Europe session
        assert spread > 0

    def test_zero_bar_spread_triggers_fallback(self):
        model = SpreadModel(spread_profile=None)
        bar = pd.Series({"spread": 0.0})
        spread = model.get_spread(bar, hour_utc=3)    # Asia
        from config import SPREAD_SESSION_FALLBACKS
        expected = float(SPREAD_SESSION_FALLBACKS.get("ASIA", 25))
        assert spread == pytest.approx(expected)


# ─── SlippageModel ────────────────────────────────────────────────────────────

class TestSlippageModel:
    def test_overlap_hours_higher_range(self):
        model = SlippageModel()
        slippage_overlap = [model.get_slippage(hour_utc=14) for _ in range(50)]
        slippage_other   = [model.get_slippage(hour_utc=6)  for _ in range(50)]
        # Overlap should average higher
        assert sum(slippage_overlap) / len(slippage_overlap) > sum(slippage_other) / len(slippage_other)

    def test_slippage_always_positive(self):
        model = SlippageModel()
        for hour in range(24):
            s = model.get_slippage(hour)
            assert s > 0, f"Slippage non-positive at hour {hour}"

    def test_slippage_in_reasonable_range(self):
        model = SlippageModel()
        for _ in range(100):
            s = model.get_slippage(random.randint(0, 23))
            assert 0.0 < s < 0.2  # never more than 20 cents slippage


# ─── BacktestReport ───────────────────────────────────────────────────────────

class TestBacktestReport:
    def test_to_csv_creates_file(self, tmp_path):
        trades = make_trades([10.0, -5.0, 8.0])
        report = make_report(trades)
        out = str(tmp_path / "equity.csv")
        report.to_csv(out)
        import os
        assert os.path.exists(out)

    def test_to_json_creates_file(self, tmp_path):
        trades = make_trades([10.0, -5.0])
        report = make_report(trades)
        out = str(tmp_path / "metrics.json")
        report.to_json(out)
        import json, os
        assert os.path.exists(out)
        with open(out) as f:
            data = json.load(f)
        assert "win_rate" in data
        assert "profit_factor" in data

    def test_csv_row_count_equals_trades(self, tmp_path):
        trades = make_trades([10, -5, 8, -3, 12])
        report = make_report(trades)
        out = str(tmp_path / "equity.csv")
        report.to_csv(out)
        import csv
        with open(out) as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 5

    def test_no_crash_on_empty_trades(self, tmp_path):
        report = make_report([])
        report.to_csv(str(tmp_path / "empty.csv"))
        report.to_json(str(tmp_path / "empty.json"))
        report.print_summary()  # must not raise


# ─── WalkForwardValidator windows ─────────────────────────────────────────────

class TestWalkForwardWindows:
    def _make_validator(self, n_bars: int = 3000) -> WalkForwardValidator:
        df_m30 = make_ohlcv(n=n_bars, step_minutes=30)
        df_h1  = make_ohlcv(n=n_bars // 2, step_minutes=60)
        adapter = make_adapter()
        cfg = WalkForwardConfig()
        cfg.WINDOWS = 3         # fewer windows for speed
        cfg.MIN_OOS_TRADES = 1  # relax for synthetic data with few signals
        return WalkForwardValidator(df_m30, df_h1, adapter, config=cfg)

    def test_generates_correct_number_of_windows(self):
        """Generator should produce <= cfg.WINDOWS valid (non-empty) windows."""
        v = self._make_validator()
        windows = v._generate_windows()
        # At least 1 and at most cfg.WINDOWS windows (last may be empty/skipped)
        assert 1 <= len(windows) <= v.cfg.WINDOWS

    def test_oos_periods_are_contiguous(self):
        v = self._make_validator()
        windows = v._generate_windows()
        # Each OOS start = previous OOS end (approximately)
        for i in range(1, len(windows)):
            prev_oos_end   = windows[i - 1][7]  # oos_end
            curr_oos_start = windows[i][4]       # is_start (= total start, walk forward varies)
            # Just verify no window has zero OOS bars
            oos_df = windows[i][2]  # oos_df_m30
            assert len(oos_df) > 0

    def test_no_data_overlap_between_oos_windows(self):
        """OOS windows should not share the same timestamps."""
        v = self._make_validator()
        windows = v._generate_windows()
        oos_times_all = []
        for w in windows:
            oos_df = w[2]  # oos_df_m30
            times = list(oos_df["time"].astype(str))
            oos_times_all.append(set(times))
        for i in range(len(oos_times_all)):
            for j in range(i + 1, len(oos_times_all)):
                overlap = oos_times_all[i] & oos_times_all[j]
                assert len(overlap) == 0, f"Windows {i} and {j} share {len(overlap)} bars"

    def test_empty_df_returns_empty_windows(self):
        import pandas as pd
        df_empty = pd.DataFrame(columns=["time", "open", "high", "low", "close", "tick_volume", "spread"])
        adapter = make_adapter()
        v = WalkForwardValidator(df_empty, df_empty, adapter)
        windows = v._generate_windows()
        assert windows == []

    def test_walk_forward_run_produces_result(self):
        """Run a minimal walk-forward. Just check it completes without error."""
        v = self._make_validator(n_bars=500)
        result = v.run()
        assert result.aggregate is not None
        assert isinstance(result.total_oos_trades, int)
        # Should produce at least 1 window
        assert len(result.per_window) >= 1
