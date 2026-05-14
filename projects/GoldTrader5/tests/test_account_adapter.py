"""
Tests for AccountAdapter.
Covers: mismatch detection, lot calculation, floor rounding, SL validation.
All tests use a mock adapter (no MT5 connection required).
"""

import math
import pytest
from unittest.mock import MagicMock, patch

from account_adapter import AccountAdapter


def make_adapter(
    digits=2, point=0.01, tick_size=0.01, tick_value=1.0,
    contract_size=100.0, volume_min=0.01, volume_max=500.0,
    volume_step=0.01, stops_level=30,
) -> AccountAdapter:
    """Return a pre-validated AccountAdapter with given broker params."""
    adapter = AccountAdapter("XAUUSDm")
    adapter.digits = digits
    adapter.point = point
    adapter.tick_size = tick_size
    adapter.tick_value = tick_value
    adapter.contract_size = contract_size
    adapter.volume_min = volume_min
    adapter.volume_max = volume_max
    adapter.volume_step = volume_step
    adapter.stops_level = stops_level
    adapter._validated = True
    return adapter


# ─── validate_at_startup ──────────────────────────────────────────────────────

class TestStartupValidation:
    def _make_mock_acc(self, currency):
        acc = MagicMock()
        acc.login = 123456
        acc.currency = currency
        acc.balance = 2000.0
        return acc

    def _make_mock_info(self):
        info = MagicMock()
        info.digits = 2
        info.point = 0.01
        info.trade_tick_size = 0.01
        info.trade_tick_value = 1.0
        info.trade_contract_size = 100.0
        info.volume_min = 0.01
        info.volume_max = 500.0
        info.volume_step = 0.01
        info.trade_stops_level = 30
        return info

    def test_standard_account_standard_symbol_ok(self):
        adapter = AccountAdapter("XAUUSDm")
        with patch("account_adapter.mt5") as mock_mt5:
            mock_mt5.account_info.return_value = self._make_mock_acc("USD")
            mock_mt5.symbol_info.return_value = self._make_mock_info()
            adapter.validate_at_startup()
        assert adapter.is_validated
        assert adapter.digits == 2

    def test_cent_account_standard_symbol_raises(self):
        adapter = AccountAdapter("XAUUSDm")
        with patch("account_adapter.mt5") as mock_mt5:
            mock_mt5.account_info.return_value = self._make_mock_acc("USC")
            mock_mt5.symbol_info.return_value = self._make_mock_info()
            with pytest.raises(SystemExit, match="MISMATCH"):
                adapter.validate_at_startup()

    def test_standard_account_cent_symbol_raises(self):
        adapter = AccountAdapter("XAUUSDc")
        with patch("account_adapter.mt5") as mock_mt5:
            mock_mt5.account_info.return_value = self._make_mock_acc("USD")
            mock_mt5.symbol_info.return_value = self._make_mock_info()
            with pytest.raises(SystemExit, match="MISMATCH"):
                adapter.validate_at_startup()

    def test_cent_account_cent_symbol_ok(self):
        adapter = AccountAdapter("XAUUSDc")
        with patch("account_adapter.mt5") as mock_mt5:
            mock_mt5.account_info.return_value = self._make_mock_acc("USC")
            mock_mt5.symbol_info.return_value = self._make_mock_info()
            adapter.validate_at_startup()
        assert adapter.is_validated

    def test_none_account_raises(self):
        adapter = AccountAdapter("XAUUSDm")
        with patch("account_adapter.mt5") as mock_mt5:
            mock_mt5.account_info.return_value = None
            mock_mt5.symbol_info.return_value = None
            with pytest.raises(SystemExit):
                adapter.validate_at_startup()


# ─── calculate_lot ────────────────────────────────────────────────────────────

class TestCalculateLot:
    """
    Standard Exness XAUUSDm params:
      tick_size=0.01, tick_value=1.0 (USD per tick per 0.01 lot)
      volume_min=0.01, volume_max=500.0, volume_step=0.01
    """

    def test_normal_lot_calculation(self):
        adapter = make_adapter()
        # balance=2000, sl=1.50, risk=1%
        # risk_amount=20, sl_ticks=150, lot=20/(150*1.0)=0.1333
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.01)
        assert lot == pytest.approx(0.13, abs=0.01)

    def test_lot_below_minimum_returns_zero(self):
        adapter = make_adapter()
        # Very small balance — lot will be < volume_min
        lot = adapter.calculate_lot(balance=10.0, sl_price_dist=5.0, risk_pct=0.01)
        assert lot == 0.0

    def test_lot_capped_at_maximum(self):
        adapter = make_adapter(volume_max=0.10)
        # Large risk would produce lot > max
        lot = adapter.calculate_lot(balance=100_000.0, sl_price_dist=0.10, risk_pct=0.05)
        assert lot <= 0.10

    def test_floor_rounding_never_exceeds_risk(self):
        adapter = make_adapter(volume_step=0.10)
        # lot before floor = 0.133 → after floor(0.133/0.10)*0.10 = 0.10
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.01)
        assert lot == pytest.approx(0.10, abs=1e-9)

    def test_floor_rounding_result_below_min_returns_zero(self):
        adapter = make_adapter(volume_min=0.10, volume_step=0.10)
        # lot=0.05 < volume_min=0.10 → skip
        lot = adapter.calculate_lot(balance=200.0, sl_price_dist=3.0, risk_pct=0.01)
        assert lot == 0.0

    def test_zero_sl_returns_zero(self):
        adapter = make_adapter()
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=0.0, risk_pct=0.01)
        assert lot == 0.0

    def test_zero_balance_returns_zero(self):
        adapter = make_adapter()
        lot = adapter.calculate_lot(balance=0.0, sl_price_dist=1.5, risk_pct=0.01)
        assert lot == 0.0

    def test_zero_risk_pct_returns_zero(self):
        adapter = make_adapter()
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.5, risk_pct=0.0)
        assert lot == 0.0

    def test_dynamic_decimals_step_0_01(self):
        adapter = make_adapter(volume_step=0.01)
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.01)
        # Should have 2 decimal places
        assert lot == round(lot, 2)

    def test_dynamic_decimals_step_0_1(self):
        adapter = make_adapter(volume_min=0.01, volume_step=0.10)
        lot = adapter.calculate_lot(balance=2000.0, sl_price_dist=0.50, risk_pct=0.01)
        # Should be multiple of 0.1
        if lot > 0:
            assert abs(lot % 0.10) < 1e-9

    def test_strong_cluster_risk_tier(self):
        adapter = make_adapter()
        lot_normal = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.01)
        lot_strong = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.015)
        assert lot_strong > lot_normal

    def test_high_dd_risk_tier(self):
        adapter = make_adapter()
        lot_normal = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.01)
        lot_dd = adapter.calculate_lot(balance=2000.0, sl_price_dist=1.50, risk_pct=0.003)
        assert lot_dd < lot_normal


# ─── normalize_price ──────────────────────────────────────────────────────────

class TestNormalizePrice:
    def test_rounds_to_digits(self):
        adapter = make_adapter(digits=2)
        assert adapter.normalize_price(1987.12345) == 1987.12

    def test_no_truncation_on_exact(self):
        adapter = make_adapter(digits=2)
        assert adapter.normalize_price(2000.00) == 2000.00


# ─── validate_sl_distance ─────────────────────────────────────────────────────

class TestValidateSLDistance:
    def test_sl_far_enough_ok(self):
        # stops_level=30 points, point=0.01 → min dist = 0.30
        adapter = make_adapter(stops_level=30, point=0.01)
        ok, reason = adapter.validate_sl_distance(entry_price=2000.00, sl_price=1999.50)
        assert ok
        assert reason == ""

    def test_sl_too_close_fail(self):
        adapter = make_adapter(stops_level=30, point=0.01)
        # dist=0.10 / 0.01 = 10 points < 30
        ok, reason = adapter.validate_sl_distance(entry_price=2000.00, sl_price=1999.90)
        assert not ok
        assert "too close" in reason

    def test_sl_exactly_at_minimum(self):
        # stops_level=30, point=0.01 → min dist = 0.30
        adapter = make_adapter(stops_level=30, point=0.01)
        ok, _ = adapter.validate_sl_distance(entry_price=2000.00, sl_price=1999.70)
        assert ok


# ─── snapshot ────────────────────────────────────────────────────────────────

class TestSnapshot:
    def test_snapshot_contains_all_fields(self):
        adapter = make_adapter()
        snap = adapter.snapshot()
        expected_keys = {
            "symbol", "digits", "point", "tick_size", "tick_value",
            "contract_size", "volume_min", "volume_max", "volume_step", "stops_level",
        }
        assert expected_keys == set(snap.keys())
