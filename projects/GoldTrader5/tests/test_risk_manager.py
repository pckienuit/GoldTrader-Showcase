"""
Tests for risk_manager.py.
Covers: tier selection, lot skip, priority ordering.
"""

import pytest
from unittest.mock import MagicMock

from risk_manager import RiskManager, select_risk_pct
from account_adapter import AccountAdapter
from config import (
    RISK_NORMAL_PCT, RISK_STRONG_CLUSTER_PCT,
    RISK_POST_LOSSES_PCT, RISK_HIGH_DD_PCT,
    CONSECUTIVE_LOSS_THRESHOLD, DD_HIGH_PCT,
    STRONG_CLUSTER_MIN_HITS,
)


def make_adapter(volume_min=0.01, volume_max=500.0, volume_step=0.01,
                 tick_size=0.01, tick_value=1.0) -> AccountAdapter:
    adapter = AccountAdapter("XAUUSDm")
    adapter.digits = 2
    adapter.point = 0.01
    adapter.tick_size = tick_size
    adapter.tick_value = tick_value
    adapter.volume_min = volume_min
    adapter.volume_max = volume_max
    adapter.volume_step = volume_step
    adapter.stops_level = 30
    adapter._validated = True
    return adapter


# ─── select_risk_pct ──────────────────────────────────────────────────────────

class TestSelectRiskPct:
    def test_normal_conditions_normal_tier(self):
        pct, tier = select_risk_pct(0, 0.0, 0, 0)
        assert pct == RISK_NORMAL_PCT
        assert tier == "NORMAL"

    def test_strong_cluster_upgrades_risk(self):
        pct, tier = select_risk_pct(0, 0.0, STRONG_CLUSTER_MIN_HITS, 0)
        assert pct == RISK_STRONG_CLUSTER_PCT
        assert tier == "STRONG_CLUSTER"

    def test_4_bearish_hits_upgrades_risk(self):
        pct, tier = select_risk_pct(0, 0.0, 0, 4)
        assert pct == RISK_STRONG_CLUSTER_PCT

    def test_post_losses_reduces_risk(self):
        pct, tier = select_risk_pct(CONSECUTIVE_LOSS_THRESHOLD, 0.0, 0, 0)
        assert pct == RISK_POST_LOSSES_PCT
        assert tier == "POST_LOSSES"

    def test_high_dd_reduces_risk_to_minimum(self):
        pct, tier = select_risk_pct(0, DD_HIGH_PCT, 0, 0)
        assert pct == RISK_HIGH_DD_PCT
        assert tier == "HIGH_DD"

    def test_dd_priority_over_consecutive_losses(self):
        """DD > 5% wins over consecutive losses."""
        pct, tier = select_risk_pct(CONSECUTIVE_LOSS_THRESHOLD, DD_HIGH_PCT, 0, 0)
        assert tier == "HIGH_DD"
        assert pct == RISK_HIGH_DD_PCT

    def test_dd_priority_over_strong_cluster(self):
        """DD > 5% wins over strong cluster bonus."""
        pct, tier = select_risk_pct(0, DD_HIGH_PCT, 4, 0)
        assert tier == "HIGH_DD"

    def test_post_losses_priority_over_strong_cluster(self):
        """Post-losses reduces risk even if cluster is strong."""
        pct, tier = select_risk_pct(CONSECUTIVE_LOSS_THRESHOLD, 0.0, 4, 0)
        assert tier == "POST_LOSSES"
        assert pct == RISK_POST_LOSSES_PCT

    def test_just_below_dd_threshold_normal(self):
        pct, tier = select_risk_pct(0, DD_HIGH_PCT - 0.001, 0, 0)
        assert tier == "NORMAL"

    def test_just_below_consecutive_threshold_normal(self):
        pct, tier = select_risk_pct(CONSECUTIVE_LOSS_THRESHOLD - 1, 0.0, 0, 0)
        assert tier == "NORMAL"

    def test_exactly_at_consecutive_threshold(self):
        pct, tier = select_risk_pct(CONSECUTIVE_LOSS_THRESHOLD, 0.0, 0, 0)
        assert tier == "POST_LOSSES"

    def test_2_cluster_hits_not_strong(self):
        """2 hits is below STRONG_CLUSTER_MIN_HITS=3."""
        pct, tier = select_risk_pct(0, 0.0, 2, 0)
        assert tier == "NORMAL"


# ─── RiskManager.calculate ────────────────────────────────────────────────────

class TestRiskManagerCalculate:
    def test_normal_trade_positive_lot(self):
        adapter = make_adapter()
        rm = RiskManager(adapter)
        decision = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=2, cluster_bearish_hits=0,
        )
        assert decision.lot > 0
        assert decision.tier_name == "NORMAL"
        assert decision.risk_pct == RISK_NORMAL_PCT

    def test_lot_skip_when_calculation_returns_zero(self):
        """Very small balance → lot < volume_min → skip."""
        adapter = make_adapter()
        rm = RiskManager(adapter)
        decision = rm.calculate(
            balance=5.0, sl_price_dist=5.0,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=0, cluster_bearish_hits=0,
        )
        assert decision.lot == 0.0

    def test_strong_cluster_larger_lot(self):
        adapter = make_adapter()
        rm = RiskManager(adapter)
        normal_dec = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=1, cluster_bearish_hits=0,
        )
        strong_dec = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=4, cluster_bearish_hits=0,
        )
        assert strong_dec.lot > normal_dec.lot

    def test_high_dd_smallest_lot(self):
        adapter = make_adapter()
        rm = RiskManager(adapter)
        dd_dec = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=DD_HIGH_PCT,
            cluster_bullish_hits=4, cluster_bearish_hits=0,
        )
        normal_dec = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=0, cluster_bearish_hits=0,
        )
        assert dd_dec.lot < normal_dec.lot
        assert dd_dec.tier_name == "HIGH_DD"

    def test_decision_contains_reason(self):
        adapter = make_adapter()
        rm = RiskManager(adapter)
        decision = rm.calculate(
            balance=2000.0, sl_price_dist=1.50,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=0, cluster_bearish_hits=0,
        )
        assert len(decision.reason) > 0

    def test_skip_decision_has_skip_in_reason(self):
        adapter = make_adapter()
        rm = RiskManager(adapter)
        decision = rm.calculate(
            balance=1.0, sl_price_dist=50.0,
            consecutive_losses=0, drawdown_pct=0.0,
            cluster_bullish_hits=0, cluster_bearish_hits=0,
        )
        assert decision.lot == 0.0
        assert "SKIP" in decision.reason
