"""Tests for RiskManager."""
from unittest.mock import MagicMock, patch
import numpy as np
import pandas as pd
import pytest


class MockSymbolInfo:
    """Mock MT5 symbol_info object."""
    def __init__(self):
        self.ask = 2050.50
        self.bid = 2050.00
        self.point = 0.01
        self.digits = 2
        self.trade_stops_level = 0
        self.trade_tick_value = 0.01
        self.trade_tick_size = 0.01
        self.trade_contract_size = 100
        self.volume_min = 0.01
        self.volume_max = 100.0
        self.volume_step = 0.01


@pytest.fixture
def mock_mt5():
    with patch("risk_manager.mt5") as mock:
        mock.symbol_info.return_value = MockSymbolInfo()
        yield mock


@pytest.fixture
def manager(mock_mt5):
    from risk_manager import RiskManager
    rm = RiskManager(symbol="XAUUSDm")
    rm._symbol_info = MockSymbolInfo()
    return rm


class TestSLDistance:
    def test_positive_sl(self, manager):
        sl = manager.calculate_sl_distance(0.005)
        assert sl > 0

    def test_sl_scales_with_vol(self, manager):
        sl_low = manager.calculate_sl_distance(0.003)
        sl_high = manager.calculate_sl_distance(0.008)
        assert sl_high > sl_low

    def test_zero_vol_zero_sl(self, manager):
        sl = manager.calculate_sl_distance(0.0)
        assert sl == 0.0


class TestTPDistance:
    def test_positive_tp(self, manager):
        tp = manager.calculate_tp_distance(10.0)
        assert tp > 0

    def test_dynamic_rr_with_df(self, manager):
        np.random.seed(42)
        n = 30
        close = 2000 + np.cumsum(np.random.randn(n) * 5)
        df = pd.DataFrame({
            "open": close + np.random.randn(n),
            "high": close + np.abs(np.random.randn(n) * 3),
            "low": close - np.abs(np.random.randn(n) * 3),
            "close": close,
            "volume": [1000.0] * n,
        })
        tp = manager.calculate_tp_distance(10.0, df)
        assert tp > 0
        rr = tp / 10.0
        assert 1.0 <= rr <= 5.0  # dynamic R:R should be reasonable


class TestLotSizing:
    def test_lot_positive(self, manager):
        lot = manager.calculate_lot_size(10000.0, 15.0, 0.6)
        assert lot >= 0

    def test_lot_scales_with_confidence(self, manager):
        lot_low = manager.calculate_lot_size(10000.0, 15.0, 0.2)
        lot_high = manager.calculate_lot_size(10000.0, 15.0, 0.8)
        assert lot_high >= lot_low

    def test_zero_sl_returns_zero(self, manager):
        lot = manager.calculate_lot_size(10000.0, 0.0, 0.5)
        assert lot == 0.0


class TestLotValidation:
    def test_below_min_bumps_to_min_when_risk_ok(self, manager):
        info = MockSymbolInfo()
        # With balance context, small lot gets bumped to volume_min
        lot = manager.validate_lot(0.001, info, balance=10000.0, sl_ticks=100, tick_value=0.01)
        assert lot == 0.01  # bumped to volume_min

    def test_below_min_returns_zero_when_risk_too_high(self, manager):
        info = MockSymbolInfo()
        # When min-lot risk > 5% of balance, returns 0
        lot = manager.validate_lot(0.001, info, balance=100.0, sl_ticks=100000, tick_value=1.0)
        assert lot == 0.0

    def test_below_min_no_context_returns_zero(self, manager):
        info = MockSymbolInfo()
        lot = manager.validate_lot(0.001, info)
        assert lot == 0.0

    def test_clamp_to_max(self, manager):
        info = MockSymbolInfo()
        lot = manager.validate_lot(500.0, info)
        assert lot == 100.0

    def test_round_to_step(self, manager):
        info = MockSymbolInfo()
        lot = manager.validate_lot(1.555, info)
        assert lot == 1.55


class TestSmartRoute:
    def test_normal_lot_stays(self, manager):
        symbol, lot = manager.smart_route(0.1)
        assert symbol == "XAUUSDm"
        assert lot == 0.1

    def test_below_min_returns_zero(self, manager):
        symbol, lot = manager.smart_route(0.001)
        assert lot == 0.0
