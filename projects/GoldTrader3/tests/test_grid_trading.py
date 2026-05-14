import pytest
import pandas as pd
from unittest.mock import MagicMock, patch
from strategies.grid_trading import GridTrading

@pytest.fixture
def grid_strategy():
    with patch("strategies.grid_trading.config") as mock_conf:
        mock_conf.strategies.grid_trading.require_sideway = False
        mock_conf.strategies.grid_trading.grid_spacing_atr = 1.0
        mock_conf.strategies.grid_trading.take_profit_atr = 0.5
        mock_conf.strategies.grid_trading.max_grid_levels = 8
        mock_conf.mt5.symbol = "XAUUSD"
        mock_conf.mt5.magic_number = 303030
        
        grid = GridTrading()
        # Override values explicitly to avoid mock issues
        grid.require_sideway = False
        grid.grid_spacing_atr = 1.0
        grid.tp_mult = 0.5
        grid.max_levels = 8
        grid.is_enabled = True
        return grid

@patch("strategies.grid_trading.mt5")
def test_grid_throttle_prevents_re_setup_near_same_price(mock_mt5, grid_strategy):
    # 1. First setup
    df1 = pd.DataFrame([{
        "close": 2000.0,
        "atr_14": 10.0
    }] * 5)
    
    signal1 = grid_strategy.analyze(df1, {})
    assert signal1 is not None
    assert signal1.action == "GRID_SETUP"
    assert grid_strategy._grid_center == 2000.0
    
    # 2. Simulate next tick slightly changed but within threshold
    df2 = pd.DataFrame([{
        "close": 2002.0,  # Price moved slightly
        "atr_14": 10.0
    }] * 5)
    
    # Analyze should throttle because 2002.0 is too close to 2000.0 
    # Spacing is 10.0 (atr) * 1.0 = 10.0. Moved = 2.0 / 10.0 = 0.2 < 0.5 threshold
    signal2 = grid_strategy.analyze(df2, {})
    
    # Should be throttled (returns None)
    assert signal2 is None
    
    # 3. Simulate price moved far enough -> new trigger allowed
    df3 = pd.DataFrame([{
        "close": 2006.0,  # Price moved 6 points (6/10 = 0.6 > 0.5 threshold)
        "atr_14": 10.0
    }] * 5)
    signal3 = grid_strategy.analyze(df3, {})
    assert signal3 is not None
    assert grid_strategy._grid_center == 2006.0
