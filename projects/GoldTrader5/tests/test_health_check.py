"""
Tests for health_check.py.
Covers: tick freshness heartbeat, MT5 connectivity, equity check.
All MT5 calls are mocked — no real MT5 needed.
"""

import time
import pytest
from unittest.mock import MagicMock, patch

from health_check import HealthCheck


def make_hc() -> HealthCheck:
    return HealthCheck(symbol="XAUUSDm", stale_timeout_s=60.0)


# ─── Tick freshness ───────────────────────────────────────────────────────────

class TestTickFreshness:
    def test_new_tick_resets_heartbeat(self):
        hc = make_hc()
        hc._last_tick_msc = 1000

        tick = MagicMock()
        tick.time_msc = 2000  # different → new tick

        with patch("health_check.mt5.symbol_info_tick", return_value=tick), \
             patch("health_check.mt5.terminal_info", return_value=MagicMock(connected=True)), \
             patch("health_check.mt5.account_info",  return_value=MagicMock(equity=2000)):
            ok, reason = hc.run_all()

        assert ok
        assert hc._last_tick_msc == 2000

    def test_stale_tick_within_timeout_is_healthy(self):
        hc = make_hc()
        hc._last_tick_msc = 1000
        hc._last_local_time = time.time()  # just seen

        tick = MagicMock()
        tick.time_msc = 1000  # same → no new tick, but recent

        with patch("health_check.mt5.symbol_info_tick", return_value=tick), \
             patch("health_check.mt5.terminal_info", return_value=MagicMock(connected=True)), \
             patch("health_check.mt5.account_info",  return_value=MagicMock(equity=2000)):
            ok, reason = hc.run_all()

        assert ok

    def test_stale_tick_beyond_timeout_fails(self):
        hc = make_hc()
        hc._last_tick_msc = 1000
        hc.age_heartbeat(65.0)  # simulate 65s no new tick

        tick = MagicMock()
        tick.time_msc = 1000  # same msc → no new tick

        with patch("health_check.mt5.symbol_info_tick", return_value=tick), \
             patch("health_check.mt5.terminal_info", return_value=MagicMock(connected=True)), \
             patch("health_check.mt5.account_info",  return_value=MagicMock(equity=2000)):
            ok, reason = hc.run_all()

        assert not ok
        assert "stalled" in reason.lower()

    def test_no_tick_returns_false(self):
        hc = make_hc()
        with patch("health_check.mt5.symbol_info_tick", return_value=None), \
             patch("health_check.mt5.terminal_info", return_value=MagicMock(connected=True)):
            ok, reason = hc.run_all()

        assert not ok
        assert "tick" in reason.lower() or "No tick" in reason

    def test_force_tick_seen_resets_msc(self):
        hc = make_hc()
        hc.force_tick_seen(9999)
        assert hc._last_tick_msc == 9999

    def test_age_heartbeat_moves_time_back(self):
        hc = make_hc()
        before = hc._last_local_time
        hc.age_heartbeat(30.0)
        assert hc._last_local_time < before - 29.0


# ─── MT5 connectivity ─────────────────────────────────────────────────────────

class TestMT5Connectivity:
    def test_disconnected_terminal_fails(self):
        hc = make_hc()
        with patch("health_check.mt5.terminal_info",
                   return_value=MagicMock(connected=False)):
            ok, reason = hc._check_mt5_connected()
        assert not ok
        assert "disconnect" in reason.lower()

    def test_none_terminal_fails(self):
        hc = make_hc()
        with patch("health_check.mt5.terminal_info", return_value=None):
            ok, reason = hc._check_mt5_connected()
        assert not ok

    def test_connected_terminal_passes(self):
        hc = make_hc()
        with patch("health_check.mt5.terminal_info",
                   return_value=MagicMock(connected=True)):
            ok, reason = hc._check_mt5_connected()
        assert ok


# ─── Equity check ─────────────────────────────────────────────────────────────

class TestEquityCheck:
    def test_positive_equity_passes(self):
        hc = make_hc()
        with patch("health_check.mt5.account_info",
                   return_value=MagicMock(equity=1500.0)):
            ok, _ = hc._check_equity()
        assert ok

    def test_zero_equity_fails(self):
        hc = make_hc()
        with patch("health_check.mt5.account_info",
                   return_value=MagicMock(equity=0.0)):
            ok, reason = hc._check_equity()
        assert not ok

    def test_negative_equity_fails(self):
        hc = make_hc()
        with patch("health_check.mt5.account_info",
                   return_value=MagicMock(equity=-100.0)):
            ok, reason = hc._check_equity()
        assert not ok

    def test_none_account_fails(self):
        hc = make_hc()
        with patch("health_check.mt5.account_info", return_value=None):
            ok, reason = hc._check_equity()
        assert not ok


# ─── Short-circuit ────────────────────────────────────────────────────────────

class TestShortCircuit:
    def test_mt5_fail_skips_other_checks(self):
        """If MT5 disconnected, tick check should not be called."""
        hc = make_hc()
        with patch("health_check.mt5.terminal_info",
                   return_value=MagicMock(connected=False)) as term_mock, \
             patch("health_check.mt5.symbol_info_tick") as tick_mock, \
             patch("health_check.mt5.account_info") as acc_mock:
            ok, reason = hc.run_all()

        assert not ok
        tick_mock.assert_not_called()
        acc_mock.assert_not_called()
