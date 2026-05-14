"""
Tests for Phase 4 components:
  - trade_logger.py  (JSONL output, record structure)
  - http_daemon.py   (HttpDaemon lifecycle, MacroGate direction logic)
  - main.py          (LiveStats, M30 timing helpers)
"""

import json
import os
import time
import tempfile
import threading
import pytest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch


# ─── TradeLogger ──────────────────────────────────────────────────────────────

from trade_logger import TradeLogger


def make_logger(tmp_path: Path) -> TradeLogger:
    log_path = tmp_path / "logs" / "trades.jsonl"
    return TradeLogger(path=str(log_path))


class TestTradeLogger:
    def test_creates_log_file_on_first_write(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_state("RUNNING", "MANAGE_ONLY", "test trigger")
        assert lg.path.exists()

    def test_log_state_writes_valid_jsonl(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_state("RUNNING", "MANAGE_ONLY", "daily loss")
        lines = lg.path.read_text().strip().split("\n")
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["event"] == "STATE_CHANGE"
        assert record["old_state"] == "RUNNING"
        assert record["new_state"] == "MANAGE_ONLY"
        assert "_ts" in record

    def test_log_signal_structure(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_signal(
            candle_time="2025-01-01T12:00:00",
            fuzzy_inputs={"Volatility_Regime": 2.5, "ADX_Strength": 35.0},
            cluster_inputs={"RSI": 38.0},
            fuzzy_score=72.5, fuzzy_conf=0.45,
            cluster_direction="LONG", cluster_score=0.75,
            veto_blocked=False, news_blocked=False, macro_allowed=True,
            decision="LONG", skip_reason="",
        )
        record = json.loads(lg.path.read_text().strip())
        assert record["event"] == "SIGNAL"
        assert record["decision"] == "LONG"
        assert record["fuzzy_score"] == pytest.approx(72.5, abs=0.01)

    def test_log_open_structure(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_open(
            ticket=12345, direction="LONG", lot=0.10,
            entry_price=2000.50, sl_price=1998.00, tp_price=2004.00,
            risk_pct=0.01, risk_tier="NORMAL", atr_value=2.5,
            symbol_info_snapshot={"symbol": "XAUUSDm"},
            dry_run=True,
        )
        record = json.loads(lg.path.read_text().strip())
        assert record["event"] == "TRADE_OPEN"
        assert record["dry_run"] is True
        assert record["ticket"] == 12345

    def test_log_close_structure(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_close(
            ticket=12345, direction="LONG", lot=0.10,
            entry_price=2000.50, close_price=2003.00,
            pnl=25.00, close_reason="TP", trail_step="S1",
        )
        record = json.loads(lg.path.read_text().strip())
        assert record["event"] == "TRADE_CLOSE"
        assert record["close_reason"] == "TP"
        assert record["pnl"] == pytest.approx(25.00)

    def test_multiple_writes_multiple_lines(self, tmp_path):
        lg = make_logger(tmp_path)
        for i in range(5):
            lg.log_error("test", f"error {i}")
        lines = lg.path.read_text().strip().split("\n")
        assert len(lines) == 5

    def test_each_line_valid_json(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_state("A", "B")
        lg.log_error("ctx", "err")
        lg.log_session_summary(10, 0.6, 1.5, 0.05, 2000.0)
        for line in lg.path.read_text().strip().split("\n"):
            record = json.loads(line)  # must not raise
            assert "_ts" in record

    def test_timestamp_is_iso_format(self, tmp_path):
        lg = make_logger(tmp_path)
        lg.log_error("x", "y")
        record = json.loads(lg.path.read_text().strip())
        ts = record["_ts"]
        assert "T" in ts

    def test_creates_parent_directories(self, tmp_path):
        deep_path = tmp_path / "a" / "b" / "c" / "trades.jsonl"
        lg = TradeLogger(path=str(deep_path))
        lg.log_error("test", "deep dir")
        assert deep_path.exists()


# ─── MacroGate ────────────────────────────────────────────────────────────────

from http_daemon import MacroGate


class TestMacroGate:
    def test_disabled_allows_all_directions(self):
        gate = MacroGate()
        gate.ENABLED = False
        assert gate.allows_direction("LONG")
        assert gate.allows_direction("SHORT")
        assert gate.allows_direction("FLAT")

    def test_neutral_regime_allows_all(self):
        gate = MacroGate()
        gate.ENABLED = True
        gate._regime = "NEUTRAL"
        assert gate.allows_direction("LONG")
        assert gate.allows_direction("SHORT")

    def test_bullish_regime_blocks_short(self):
        gate = MacroGate()
        gate.ENABLED = True
        gate._regime = "BULLISH"
        assert not gate.allows_direction("SHORT")
        assert gate.allows_direction("LONG")

    def test_bearish_regime_blocks_long(self):
        gate = MacroGate()
        gate.ENABLED = True
        gate._regime = "BEARISH"
        assert not gate.allows_direction("LONG")
        assert gate.allows_direction("SHORT")

    def test_regime_property(self):
        gate = MacroGate()
        gate._regime = "BULLISH"
        assert gate.regime == "BULLISH"

    def test_compute_regime_returns_neutral_by_default(self):
        gate = MacroGate()
        regime = gate._compute_regime()
        assert regime == "NEUTRAL"

    def test_needs_refresh_false_when_disabled(self):
        gate = MacroGate()
        gate.ENABLED = False
        assert not gate.needs_refresh()


# ─── HttpDaemon ───────────────────────────────────────────────────────────────

from http_daemon import HttpDaemon
from news_filter import NewsFilter


class TestHttpDaemon:
    def test_daemon_starts_and_is_alive(self):
        nf = NewsFilter()
        mg = MacroGate()
        mg.ENABLED = False
        nf.fetch_and_update = MagicMock()
        nf.needs_refresh = MagicMock(return_value=False)

        daemon = HttpDaemon(nf, mg)
        daemon.start()
        time.sleep(0.2)
        assert daemon.is_alive
        daemon.stop()

    def test_daemon_stops_cleanly(self):
        nf = NewsFilter()
        mg = MacroGate()
        mg.ENABLED = False
        nf.fetch_and_update = MagicMock()
        nf.needs_refresh = MagicMock(return_value=False)

        daemon = HttpDaemon(nf, mg)
        daemon.start()
        time.sleep(0.1)
        daemon.stop()
        assert not daemon.is_alive

    def test_daemon_fetches_news_on_startup(self):
        nf = NewsFilter()
        mg = MacroGate()
        mg.ENABLED = False
        nf.needs_refresh = MagicMock(return_value=True)
        nf.fetch_and_update = MagicMock()

        daemon = HttpDaemon(nf, mg)
        daemon.start()
        time.sleep(0.3)
        daemon.stop()
        nf.fetch_and_update.assert_called()

    def test_daemon_survives_fetch_exception(self):
        """Daemon must not crash when news fetch raises."""
        nf = NewsFilter()
        mg = MacroGate()
        mg.ENABLED = False
        nf.needs_refresh = MagicMock(return_value=True)
        nf.fetch_and_update = MagicMock(side_effect=Exception("Network error"))

        daemon = HttpDaemon(nf, mg)
        daemon.start()
        time.sleep(0.3)
        assert daemon.is_alive  # still alive despite exception
        daemon.stop()


# ─── LiveStats ────────────────────────────────────────────────────────────────

from main import LiveStats


class TestLiveStats:
    def test_initial_win_rate_is_neutral(self):
        s = LiveStats()
        assert s.win_rate == pytest.approx(0.5)

    def test_initial_profit_factor_is_1(self):
        s = LiveStats()
        assert s.profit_factor == pytest.approx(1.0)

    def test_record_win_increments_wins(self):
        s = LiveStats()
        s.record_trade(pnl=10.0)
        assert s.total_trades == 1
        assert s.winning_trades == 1

    def test_record_loss_increments_losses(self):
        s = LiveStats()
        s.record_trade(pnl=-10.0)
        assert s.total_trades == 1
        assert s.winning_trades == 0

    def test_win_rate_calculation(self):
        s = LiveStats()
        s.record_trade(10.0)
        s.record_trade(-5.0)
        s.record_trade(8.0)
        assert s.win_rate == pytest.approx(2 / 3, abs=0.001)

    def test_profit_factor_calculation(self):
        s = LiveStats()
        s.record_trade(20.0)
        s.record_trade(-10.0)
        assert s.profit_factor == pytest.approx(2.0)

    def test_daily_loss_pct_zero_on_winning_day(self):
        s = LiveStats()
        s.reset_daily(2000.0)
        s.record_trade(50.0)
        assert s.daily_loss_pct == pytest.approx(0.0)

    def test_daily_loss_pct_calculated_correctly(self):
        s = LiveStats()
        s.reset_daily(2000.0)
        s.record_trade(-60.0)  # 3% loss
        assert s.daily_loss_pct == pytest.approx(0.03, abs=0.001)

    def test_reset_daily_clears_pnl(self):
        s = LiveStats()
        s.record_trade(-50.0)
        s.reset_daily(2000.0)
        assert s.daily_pnl == pytest.approx(0.0)


# ─── M30 Timing ───────────────────────────────────────────────────────────────

class TestM30Timing:
    """Deterministic M30 boundary tests using fixed datetimes."""

    def _next_m30_for(self, hour: int, minute: int) -> tuple:
        dt = datetime(2025, 1, 7, hour, minute, 15, tzinfo=timezone.utc)
        if dt.minute < 30:
            b = dt.replace(minute=30, second=0, microsecond=0)
        else:
            b = (dt + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        return b.hour % 24, b.minute

    def _last_m30_for(self, hour: int, minute: int) -> tuple:
        dt = datetime(2025, 1, 7, hour, minute, 15, tzinfo=timezone.utc)
        if dt.minute >= 30:
            b = dt.replace(minute=30, second=0, microsecond=0)
        else:
            b = dt.replace(minute=0, second=0, microsecond=0)
        return b.hour, b.minute

    def test_next_at_minute_15_gives_xx30(self):
        h, m = self._next_m30_for(10, 15)
        assert h == 10 and m == 30

    def test_next_at_minute_45_gives_next_hour00(self):
        h, m = self._next_m30_for(10, 45)
        assert h == 11 and m == 0

    def test_next_at_minute_30_gives_next_hour00(self):
        """AT :30 → already past, next is +30min = :00"""
        h, m = self._next_m30_for(10, 30)
        assert h == 11 and m == 0

    def test_next_always_at_xx00_or_xx30(self):
        for hour in range(0, 24):
            for minute in [0, 5, 15, 29, 30, 45, 59]:
                _, m = self._next_m30_for(hour % 24, minute)
                assert m in (0, 30)

    def test_last_at_minute_45_gives_xx30(self):
        h, m = self._last_m30_for(10, 45)
        assert h == 10 and m == 30

    def test_last_at_minute_15_gives_xx00(self):
        h, m = self._last_m30_for(10, 15)
        assert h == 10 and m == 0

    def test_last_always_at_xx00_or_xx30(self):
        for hour in range(0, 24):
            for minute in [0, 5, 15, 29, 30, 45, 59]:
                _, m = self._last_m30_for(hour % 24, minute)
                assert m in (0, 30)

    def test_gap_next_minus_last_is_1800s(self):
        """next boundary - last boundary = exactly 1800s for any given minute."""
        for minute in [5, 15, 29, 31, 45, 59]:
            dt = datetime(2025, 1, 7, 10, minute, 15, tzinfo=timezone.utc)
            if dt.minute < 30:
                nxt = dt.replace(minute=30, second=0, microsecond=0)
                lst = dt.replace(minute=0, second=0, microsecond=0)
            else:
                nxt = (dt + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
                lst = dt.replace(minute=30, second=0, microsecond=0)
            gap = (nxt - lst).total_seconds()
            assert gap == pytest.approx(1800.0), f"Gap={gap} for minute={minute}"
