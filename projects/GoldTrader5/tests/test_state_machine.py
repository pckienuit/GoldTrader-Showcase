"""
Tests for state_machine.py.
Covers: all state transitions, circuit breakers, auto-recovery, disconnect logic.
"""

import time
import pytest
from unittest.mock import patch

from state_machine import StateMachine, BotState
from config import (
    DD_EMERGENCY_PCT, DD_HIGH_PCT, DAILY_LOSS_LIMIT_PCT,
    CONSECUTIVE_LOSS_STATE_TRIGGER, CONSECUTIVE_LOSS_COOLDOWN_S,
)


def fresh() -> StateMachine:
    sm = StateMachine()
    sm.equity_peak = 2000.0
    return sm


# ─── Startup transitions ─────────────────────────────────────────────────────

class TestStartup:
    def test_initial_state_is_starting(self):
        sm = StateMachine()
        assert sm.state == BotState.STARTING

    def test_start_transitions_to_running(self):
        sm = StateMachine()
        sm.start()
        assert sm.state == BotState.RUNNING

    def test_fail_startup_transitions_to_stopped(self):
        sm = StateMachine()
        sm.fail_startup()
        assert sm.state == BotState.STOPPED


# ─── Circuit breakers ─────────────────────────────────────────────────────────

class TestCircuitBreakers:
    def test_emergency_dd_triggers_emergency_close(self):
        sm = fresh()
        sm.start()
        sm.drawdown_pct = DD_EMERGENCY_PCT
        sm._apply_circuit_breakers()
        assert sm.state == BotState.EMERGENCY_CLOSE

    def test_dd_above_emergency_triggers_emergency(self):
        sm = fresh()
        sm.start()
        sm.drawdown_pct = DD_EMERGENCY_PCT + 0.01
        sm._apply_circuit_breakers()
        assert sm.state == BotState.EMERGENCY_CLOSE

    def test_daily_loss_triggers_manage_only(self):
        sm = fresh()
        sm.start()
        sm.daily_loss_pct = DAILY_LOSS_LIMIT_PCT
        sm._apply_circuit_breakers()
        assert sm.state == BotState.MANAGE_ONLY

    def test_daily_loss_above_limit_triggers_manage_only(self):
        sm = fresh()
        sm.start()
        sm.daily_loss_pct = DAILY_LOSS_LIMIT_PCT + 0.01
        sm._apply_circuit_breakers()
        assert sm.state == BotState.MANAGE_ONLY

    def test_consecutive_losses_triggers_manage_only(self):
        sm = fresh()
        sm.start()
        sm.consecutive_losses = CONSECUTIVE_LOSS_STATE_TRIGGER
        sm._apply_circuit_breakers()
        assert sm.state == BotState.MANAGE_ONLY

    def test_emergency_takes_priority_over_daily_loss(self):
        sm = fresh()
        sm.start()
        sm.drawdown_pct = DD_EMERGENCY_PCT
        sm.daily_loss_pct = DAILY_LOSS_LIMIT_PCT
        sm._apply_circuit_breakers()
        assert sm.state == BotState.EMERGENCY_CLOSE

    def test_cb_not_applied_when_stopped(self):
        sm = fresh()
        sm.state = BotState.STOPPED
        sm.drawdown_pct = DD_EMERGENCY_PCT + 0.05
        sm._apply_circuit_breakers()
        assert sm.state == BotState.STOPPED  # Should not change

    def test_on_trade_result_increments_consecutive_losses(self):
        sm = fresh()
        sm.start()
        sm.on_trade_result(pnl=-10.0, balance=1990.0)
        assert sm.consecutive_losses == 1

    def test_on_trade_result_resets_consecutive_on_win(self):
        sm = fresh()
        sm.start()
        sm.consecutive_losses = 3
        sm.on_trade_result(pnl=20.0, balance=2020.0)
        assert sm.consecutive_losses == 0

    def test_on_trade_result_updates_equity_peak(self):
        sm = fresh()
        sm.start()
        sm.on_trade_result(pnl=100.0, balance=2100.0)
        assert sm.equity_peak == 2100.0

    def test_on_trade_result_computes_drawdown(self):
        sm = fresh()
        sm.start()
        sm.equity_peak = 2000.0
        sm.on_trade_result(pnl=-200.0, balance=1800.0)
        assert sm.drawdown_pct == pytest.approx(0.10, abs=1e-9)


# ─── Disconnect / Reconnect ───────────────────────────────────────────────────

class TestDisconnect:
    def test_on_disconnected_from_running(self):
        sm = fresh()
        sm.start()
        sm.on_disconnected()
        assert sm.state == BotState.DISCONNECTED

    def test_on_disconnected_from_manage_only(self):
        sm = fresh()
        sm.start()
        sm._enter_manage_only("daily loss")
        sm.on_disconnected()
        assert sm.state == BotState.DISCONNECTED

    def test_on_disconnected_doesnt_override_stopped(self):
        sm = fresh()
        sm.state = BotState.STOPPED
        sm.on_disconnected()
        assert sm.state == BotState.STOPPED

    def test_reconnect_ok_goes_to_running(self):
        sm = fresh()
        sm.start()
        sm.equity_peak = 2000.0
        sm.on_disconnected()
        sm.on_reconnected(current_equity=1980.0)  # DD=1% < 5%
        assert sm.state == BotState.RUNNING

    def test_reconnect_high_dd_goes_to_manage_only(self):
        sm = fresh()
        sm.start()
        sm.equity_peak = 2000.0
        sm.on_disconnected()
        sm.on_reconnected(current_equity=1850.0)  # DD=7.5% > 5%
        assert sm.state == BotState.MANAGE_ONLY

    def test_reconnect_emergency_dd_goes_to_emergency(self):
        sm = fresh()
        sm.start()
        sm.equity_peak = 2000.0
        sm.on_disconnected()
        sm.on_reconnected(current_equity=1700.0)  # DD=15% > 12%
        assert sm.state == BotState.EMERGENCY_CLOSE


# ─── Emergency close ─────────────────────────────────────────────────────────

class TestEmergencyClose:
    def test_on_emergency_closed_goes_to_stopped(self):
        sm = fresh()
        sm.state = BotState.EMERGENCY_CLOSE
        sm.on_emergency_closed()
        assert sm.state == BotState.STOPPED


# ─── Auto-recovery ────────────────────────────────────────────────────────────

class TestAutoRecovery:
    def test_consecutive_loss_manage_only_recovers_after_cooldown(self):
        sm = fresh()
        sm.start()
        sm._enter_manage_only("consecutive losses")
        # Simulate cooldown elapsed
        sm._manage_only_since -= CONSECUTIVE_LOSS_COOLDOWN_S + 1
        sm.check_auto_recovery()
        assert sm.state == BotState.RUNNING
        assert sm.consecutive_losses == 0

    def test_consecutive_manage_only_no_recovery_before_cooldown(self):
        sm = fresh()
        sm.start()
        sm._enter_manage_only("consecutive losses")
        sm.check_auto_recovery()
        assert sm.state == BotState.MANAGE_ONLY

    def test_daily_loss_manage_only_does_not_auto_recover(self):
        sm = fresh()
        sm.start()
        sm._enter_manage_only("Daily loss limit")
        sm._manage_only_since -= CONSECUTIVE_LOSS_COOLDOWN_S + 1
        sm.check_auto_recovery()
        assert sm.state == BotState.MANAGE_ONLY  # No auto-recovery for daily loss

    def test_reset_daily_stats_recovers_daily_loss_manage_only(self):
        sm = fresh()
        sm.start()
        sm._enter_manage_only("Daily loss limit")
        sm.reset_daily_stats()
        assert sm.state == BotState.RUNNING
        assert sm.daily_loss_pct == 0.0


# ─── Permission queries ───────────────────────────────────────────────────────

class TestPermissions:
    def test_running_can_open_new(self):
        sm = fresh(); sm.start()
        assert sm.can_open_new()

    def test_manage_only_cannot_open_new(self):
        sm = fresh(); sm.start()
        sm._enter_manage_only("test")
        assert not sm.can_open_new()

    def test_manage_only_can_manage_existing(self):
        sm = fresh(); sm.start()
        sm._enter_manage_only("test")
        assert sm.can_manage_existing()

    def test_disconnected_cannot_manage_existing(self):
        sm = fresh(); sm.start()
        sm.on_disconnected()
        assert not sm.can_manage_existing()

    def test_emergency_close_should_close_all(self):
        sm = fresh(); sm.start()
        sm.state = BotState.EMERGENCY_CLOSE
        assert sm.should_close_all()

    def test_running_should_not_close_all(self):
        sm = fresh(); sm.start()
        assert not sm.should_close_all()

    def test_disconnected_mt5_not_usable(self):
        sm = fresh(); sm.start()
        sm.on_disconnected()
        assert not sm.is_mt5_usable()

    def test_running_mt5_usable(self):
        sm = fresh(); sm.start()
        assert sm.is_mt5_usable()
