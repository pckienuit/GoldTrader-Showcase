import pytest
from unittest.mock import MagicMock, patch
from execution.sl_tp_manager import SlTpManager

@pytest.fixture
def mock_deps():
    connector = MagicMock()
    executor = MagicMock()
    with patch("execution.sl_tp_manager.config") as mock_conf:
        mock_conf.mt5.symbol = "XAUUSD"
        mock_conf.sl_tp.trailing_stop_atr_multiplier = 2.0
        mock_conf.sl_tp.breakeven_trigger_atr = 1.0
        yield connector, executor, mock_conf

@pytest.fixture
def manager(mock_deps):
    connector, executor, config = mock_deps
    return SlTpManager(connector, executor)

@patch("execution.sl_tp_manager.mt5")
def test_update_sl_tp_no_positions(mock_mt5, manager):
    # Arrange
    manager.executor.get_open_positions.return_value = []
    
    # Act
    manager.update_sl_tp(current_atr=1.0, current_tick=None)
    
    # Assert
    mock_mt5.order_send.assert_not_called()

@patch("execution.sl_tp_manager.mt5")
def test_breakeven_trigger_buy(mock_mt5, manager):
    # Arrange
    mock_mt5.POSITION_TYPE_BUY = 0
    mock_mt5.POSITION_TYPE_SELL = 1
    mock_mt5.TRADE_ACTION_SLTP = 6
    mock_mt5.TRADE_RETCODE_DONE = 10009
    
    pos = MagicMock()
    pos.ticket = 123456
    pos.type = mock_mt5.POSITION_TYPE_BUY
    pos.price_open = 2000.0
    pos.sl = 1990.0
    pos.tp = 2050.0
    pos.profit = 10.0
    
    manager.executor.get_open_positions.return_value = [pos]
    manager.executor.magic = 999
    
    # ATR = 2.0. BE Trigger = 1.0 * ATR = 2.0 points.
    # Current price 2003.0 (dist 3.0 > 2.0)
    current_tick = MagicMock()
    current_tick.bid = 2003.0
    current_tick.ask = 2003.5
    
    symbol_info = MagicMock()
    symbol_info.digits = 2
    mock_mt5.symbol_info.return_value = symbol_info
    
    mock_mt5.order_send.return_value.retcode = mock_mt5.TRADE_RETCODE_DONE
    
    # Act
    manager.update_sl_tp(current_atr=2.0, current_tick=current_tick)
    
    # Assert
    # BE price = entry + (1.5 * spread) = 2000.0 + (1.5 * 0.5) = 2000.75
    mock_mt5.order_send.assert_called_once()
    args = mock_mt5.order_send.call_args[0][0]
    assert args["sl"] == 2000.75

@patch("execution.sl_tp_manager.mt5")
def test_trailing_stop_buy(mock_mt5, manager):
    # Arrange
    mock_mt5.POSITION_TYPE_BUY = 0
    mock_mt5.POSITION_TYPE_SELL = 1
    mock_mt5.TRADE_ACTION_SLTP = 6
    mock_mt5.TRADE_RETCODE_DONE = 10009
    
    pos = MagicMock()
    pos.ticket = 123456
    pos.type = mock_mt5.POSITION_TYPE_BUY
    pos.price_open = 2000.0
    pos.sl = 2001.0 # Already at BE
    pos.tp = 2050.0
    
    manager.executor.get_open_positions.return_value = [pos]
    
    # ATR = 2.0
    # BE Trigger = 2.0
    # Trailing Multiplier = 2.0 -> Trailing points = 4.0
    # Price needs to be above BE + Trailing = 2000 + 2 + 4 = 2006
    
    current_tick = MagicMock()
    current_tick.bid = 2010.0 # Price moved significantly
    current_tick.ask = 2010.5
    
    symbol_info = MagicMock()
    symbol_info.digits = 2
    mock_mt5.symbol_info.return_value = symbol_info
    
    mock_mt5.order_send.return_value.retcode = mock_mt5.TRADE_RETCODE_DONE
    
    # Act
    manager.update_sl_tp(current_atr=2.0, current_tick=current_tick)
    
    # Assert
    # Trail level = bid - trailing_points = 2010.0 - 4.0 = 2006.0
    mock_mt5.order_send.assert_called_once()
    args = mock_mt5.order_send.call_args[0][0]
    assert args["sl"] == 2006.0
