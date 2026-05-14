import pytest
from unittest.mock import MagicMock, patch
from execution.position_sizer import PositionSizer

@pytest.fixture
def mock_config():
    with patch("execution.position_sizer.config") as mock:
        mock.risk.max_risk_per_trade_pct = 1.0
        mock.risk.max_daily_drawdown_pct = 5.0
        mock.risk.max_total_drawdown_pct = 20.0
        mock.risk.initial_balance = 10000.0
        mock.mt5.symbol = "XAUUSD"
        mock.strategies.grid_trading.lot_per_level_pct = 0.5
        yield mock

@pytest.fixture
def sizer(mock_config):
    return PositionSizer()

def test_check_drawdown_limits_allowed(sizer):
    # Arrange
    account_info = MagicMock()
    account_info.equity = 10000.0
    account_info.balance = 10000.0
    
    # Act
    result = sizer.check_drawdown_limits(account_info)
    
    # Assert
    assert result is True

def test_check_drawdown_limits_total_reached(sizer):
    # Arrange
    # Initial balance is 10000, 20% DD is 8000
    account_info = MagicMock()
    account_info.equity = 7900.0 
    account_info.balance = 10000.0
    
    # Act
    result = sizer.check_drawdown_limits(account_info)
    
    # Assert
    assert result is False

def test_check_drawdown_limits_daily_reached(sizer):
    # Arrange
    # Daily 5% limit. Balance 10000. 5% DD is 9500 equity.
    account_info = MagicMock()
    account_info.equity = 9400.0
    account_info.balance = 10000.0
    
    # Act
    result = sizer.check_drawdown_limits(account_info)
    
    # Assert
    assert result is False

@patch("execution.position_sizer.mt5")
def test_calculate_lot_size_standard(mock_mt5, sizer, mock_config):
    # Arrange
    mock_mt5.account_info.return_value.equity = 10000.0
    mock_mt5.account_info.return_value.balance = 10000.0
    
    symbol_info = MagicMock()
    symbol_info.trade_tick_value = 1.0
    symbol_info.trade_tick_size = 0.01
    symbol_info.volume_min = 0.01
    symbol_info.volume_max = 500.0
    symbol_info.volume_step = 0.01
    mock_mt5.symbol_info.return_value = symbol_info
    
    # 1% risk of 10000 = 100 USD
    # SL of 1.0 price distance
    # SL distance in ticks = 1.0 / 0.01 = 100 ticks
    # Tick value = 1.0
    # SL value per lot = 100 * 1.0 = 100 USD
    # Lot = 100 / 100 = 1.0
    
    sl_points = 1.0
    
    # Act
    lot = sizer.calculate_lot_size(sl_points, strategy_name="Momentum")
    
    # Assert
    assert lot == 1.0

@patch("execution.position_sizer.mt5")
def test_calculate_lot_size_grid(mock_mt5, sizer, mock_config):
    # Arrange
    mock_mt5.account_info.return_value.equity = 10000.0
    mock_mt5.account_info.return_value.balance = 10000.0
    
    symbol_info = MagicMock()
    symbol_info.trade_tick_value = 1.0
    symbol_info.trade_tick_size = 0.01
    symbol_info.volume_min = 0.01
    symbol_info.volume_max = 500.0
    symbol_info.volume_step = 0.01
    mock_mt5.symbol_info.return_value = symbol_info
    
    # Grid risk is 0.5% = 50 USD
    # SL of 1.0 price -> 100 ticks
    # SL value = 100 USD per lot
    # Lot = 50 / 100 = 0.5
    
    sl_points = 1.0
    
    # Act
    lot = sizer.calculate_lot_size(sl_points, strategy_name="Grid Trading")
    
    # Assert
    assert lot == 0.5

@patch("execution.position_sizer.mt5")
def test_calculate_lot_size_clipping(mock_mt5, sizer, mock_config):
    # Arrange
    mock_mt5.account_info.return_value.equity = 10000.0
    mock_mt5.account_info.return_value.balance = 10000.0
    
    symbol_info = MagicMock()
    symbol_info.trade_tick_value = 1.0
    symbol_info.trade_tick_size = 0.01
    symbol_info.volume_min = 0.1 # High min
    symbol_info.volume_max = 1.0 # Low max
    symbol_info.volume_step = 0.1
    mock_mt5.symbol_info.return_value = symbol_info
    
    # 1. Very small calculated lot -> should be min
    sl_points = 100.0 # Huge SL -> small lot
    lot_small = sizer.calculate_lot_size(sl_points)
    assert lot_small == 0.1
    
    # 2. Very large calculated lot -> should be max
    sl_points = 0.01 # Tiny SL -> huge lot
    lot_large = sizer.calculate_lot_size(sl_points)
    assert lot_large == 1.0
