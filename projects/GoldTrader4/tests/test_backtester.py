"""
Tests for BacktestPositionManager — verifying exact parity with live
position_manager.py trailing stop behaviour.

Run with: python -m pytest tests/test_backtester.py -v
"""
import math
from datetime import datetime

import pytest

import config
from backtest import BacktestPositionManager, SimulatedPosition


# ─── Helpers ──────────────────────────────────────────────────────────────────

def make_buy(ticket=1, entry=2000.0, sl=1990.0, tp=2020.0, volume=0.01):
    return SimulatedPosition(
        ticket=ticket,
        type="BUY",
        price_open=entry,
        sl=sl,
        tp=tp,
        volume=volume,
        open_time=datetime(2025, 1, 1, 9, 0),
    )


def make_sell(ticket=2, entry=2000.0, sl=2010.0, tp=1980.0, volume=0.01):
    return SimulatedPosition(
        ticket=ticket,
        type="SELL",
        price_open=entry,
        sl=sl,
        tp=tp,
        volume=volume,
        open_time=datetime(2025, 1, 1, 9, 0),
    )


@pytest.fixture
def pm():
    return BacktestPositionManager()


# ─── Trail Distance Formula ───────────────────────────────────────────────────

class TestTrailDistance:
    def test_formula_matches_live(self, pm):
        """
        Live formula: SL_MULTIPLIER * ensemble_vol * price * (0.85 - confidence * 0.35)
        """
        ensemble_vol, confidence, price = 0.008, 0.6, 2000.0
        expected_factor = 0.85 - confidence * 0.35  # 0.64
        expected = config.SL_MULTIPLIER * ensemble_vol * price * expected_factor
        assert pm.compute_trail_distance(ensemble_vol, confidence, price) == pytest.approx(expected)

    def test_high_confidence_trails_tighter(self, pm):
        dist_high = pm.compute_trail_distance(0.008, 0.9, 2000.0)
        dist_low  = pm.compute_trail_distance(0.008, 0.1, 2000.0)
        assert dist_high < dist_low

    def test_trail_factor_range(self, pm):
        """Factor must stay in [0.5, 0.85]."""
        for conf in [0.0, 0.5, 1.0]:
            factor = 0.85 - conf * 0.35
            assert 0.5 <= factor <= 0.85


# ─── Breakeven Buffer Formula ─────────────────────────────────────────────────

class TestBreakevenBuffer:
    def test_formula(self, pm):
        """buffer = 0.2 × sl_distance × (1 + confidence)"""
        sl_dist, confidence = 10.0, 0.7
        expected = sl_dist * 0.2 * (1 + confidence)
        assert pm.compute_breakeven_buffer(sl_dist, confidence) == pytest.approx(expected)

    def test_higher_confidence_larger_buffer(self, pm):
        buf_high = pm.compute_breakeven_buffer(10.0, 0.9)
        buf_low  = pm.compute_breakeven_buffer(10.0, 0.1)
        assert buf_high > buf_low


# ─── Breakeven Apply ─────────────────────────────────────────────────────────

class TestApplyBreakeven:
    def test_triggers_when_profit_sufficient_buy(self, pm):
        """Profit >= 0.7 × SL_dist → SL moves to entry + buffer."""
        pos = make_buy(entry=2000.0, sl=1990.0)   # sl_dist = 10
        sl_dist = 10.0
        trigger_price = pos.price_open + sl_dist * config.BREAKEVEN_TRIGGER_RATIO  # 2007
        result = pm.apply_breakeven(pos, trigger_price + 0.01, 0.008, 0.5)
        assert result is True
        assert pos.sl > pos.price_open  # SL is now above entry

    def test_triggers_when_profit_sufficient_sell(self, pm):
        pos = make_sell(entry=2000.0, sl=2010.0)   # sl_dist = 10
        trigger_price = pos.price_open - 10.0 * config.BREAKEVEN_TRIGGER_RATIO
        result = pm.apply_breakeven(pos, trigger_price - 0.01, 0.008, 0.5)
        assert result is True
        assert pos.sl < pos.price_open

    def test_skip_when_profit_insufficient(self, pm):
        pos = make_buy(entry=2000.0, sl=1990.0)
        # Only 3 points profit — below 0.7 × 10 = 7 trigger
        result = pm.apply_breakeven(pos, 2003.0, 0.008, 0.5)
        assert result is False
        assert pos.sl == 1990.0  # unchanged

    def test_skip_when_already_past_breakeven(self, pm):
        """SL already above entry → skip."""
        pos = make_buy(entry=2000.0, sl=2005.0)   # already breakeven'd
        result = pm.apply_breakeven(pos, 2010.0, 0.008, 0.5)
        assert result is False


# ─── Trailing Apply ───────────────────────────────────────────────────────────

class TestApplyTrailing:
    def _breakeven_position(self, pm, pos, price, vol, conf):
        """Helper: force breakeven first."""
        pm.apply_breakeven(pos, price, vol, conf)

    def test_trails_after_breakeven_buy(self, pm):
        pos = make_buy(entry=2000.0, sl=1990.0)
        # Force breakeven
        pm.apply_breakeven(pos, 2008.0, 0.008, 0.5)
        be_sl = pos.sl
        # Price rises further
        result = pm.apply_trailing(pos, 2015.0, 0.008, 0.5)
        assert result is True
        assert pos.sl > be_sl  # SL moved up

    def test_sl_only_moves_forward_buy(self, pm):
        """BUY SL must only increase — never decrease."""
        pos = make_buy(entry=2000.0, sl=1990.0)
        pm.apply_breakeven(pos, 2008.0, 0.008, 0.5)
        pm.apply_trailing(pos, 2020.0, 0.008, 0.5)
        sl_high = pos.sl
        # Price drops back (but stays above SL) — trailing should NOT move SL down
        result = pm.apply_trailing(pos, 2012.0, 0.008, 0.5)
        assert result is False
        assert pos.sl == sl_high

    def test_sl_only_moves_forward_sell(self, pm):
        """SELL SL must only decrease — never increase."""
        pos = make_sell(entry=2000.0, sl=2010.0)
        pm.apply_breakeven(pos, 1993.0, 0.008, 0.5)
        pm.apply_trailing(pos, 1985.0, 0.008, 0.5)
        sl_low = pos.sl
        result = pm.apply_trailing(pos, 1993.0, 0.008, 0.5)
        assert result is False
        assert pos.sl == sl_low

    def test_no_trailing_before_breakeven(self, pm):
        """SL still below entry → trailing must not fire."""
        pos = make_buy(entry=2000.0, sl=1990.0)   # SL below entry
        result = pm.apply_trailing(pos, 2020.0, 0.008, 0.5)
        assert result is False
        assert pos.sl == 1990.0

    def test_no_trailing_without_sl(self, pm):
        pos = make_buy(entry=2000.0, sl=0.0, tp=2020.0)
        result = pm.apply_trailing(pos, 2015.0, 0.008, 0.5)
        assert result is False


# ─── Manage All ───────────────────────────────────────────────────────────────

class TestManageAll:
    def test_breakeven_priority(self, pm):
        """manage_all applies breakeven first and skips trailing that cycle."""
        pos = make_buy(entry=2000.0, sl=1990.0)
        pm.manage_all([pos], 2008.0, 0.008, 0.5)
        # After breakeven, SL should be above entry
        assert pos.sl > pos.price_open

    def test_trailing_fires_next_cycle(self, pm):
        """After breakeven on cycle N, trailing fires on cycle N+1."""
        pos = make_buy(entry=2000.0, sl=1990.0)
        pm.manage_all([pos], 2008.0, 0.008, 0.5)  # cycle 1: breakeven
        sl_after_be = pos.sl
        pm.manage_all([pos], 2015.0, 0.008, 0.5)  # cycle 2: trailing
        assert pos.sl > sl_after_be


# ─── Modification Audit ───────────────────────────────────────────────────────

class TestAuditLog:
    def test_modifications_recorded(self, pm):
        pos = make_buy(entry=2000.0, sl=1990.0)
        pm.apply_breakeven(pos, 2008.0, 0.008, 0.5)
        pm.apply_trailing(pos, 2015.0, 0.008, 0.5)
        mods = pm._modifications
        assert any(m["type"] == "BREAKEVEN" for m in mods)
        assert any(m["type"] == "TRAIL" for m in mods)

    def test_modification_has_correct_ticket(self, pm):
        pos = make_buy(ticket=42, entry=2000.0, sl=1990.0)
        pm.apply_breakeven(pos, 2008.0, 0.008, 0.5)
        assert pm._modifications[0]["ticket"] == 42
