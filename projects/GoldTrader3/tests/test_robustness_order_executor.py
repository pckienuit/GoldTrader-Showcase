from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from execution.order_executor import OrderExecutor
from strategies.base_strategy import Signal


def _sample_signal() -> Signal:
    return Signal(
        action="BUY",
        price=2000.0,
        sl_points=2.0,
        tp_points=3.0,
        strategy_name="TestStrategy",
    )


@patch("execution.order_executor.mt5")
def test_execute_signal_network_lost(mock_mt5):
    connector = MagicMock()
    connector.ensure_connection.return_value = False

    executor = OrderExecutor(connector)
    result = executor.execute_signal(_sample_signal())

    assert result is False
    mock_mt5.order_send.assert_not_called()


@patch("execution.order_executor.mt5")
def test_execute_signal_insufficient_funds(mock_mt5):
    connector = MagicMock()
    connector.ensure_connection.return_value = True

    mock_mt5.ORDER_TYPE_BUY = 0
    mock_mt5.ORDER_TYPE_SELL = 1
    mock_mt5.TRADE_ACTION_DEAL = 1
    mock_mt5.ORDER_TIME_GTC = 0
    mock_mt5.ORDER_FILLING_IOC = 1
    mock_mt5.positions_get.return_value = []
    mock_mt5.symbol_info.return_value = SimpleNamespace(ask=2000.0, bid=1999.8, digits=2)

    executor = OrderExecutor(connector)
    with patch.object(executor.sizer, "calculate_lot_size", return_value=0.0):
        result = executor.execute_signal(_sample_signal())

    assert result is False
    mock_mt5.order_send.assert_not_called()


@patch("execution.order_executor.mt5")
def test_execute_signal_broker_rejects_all_retries(mock_mt5):
    connector = MagicMock()
    connector.ensure_connection.return_value = True

    mock_mt5.ORDER_TYPE_BUY = 0
    mock_mt5.ORDER_TYPE_SELL = 1
    mock_mt5.TRADE_ACTION_DEAL = 1
    mock_mt5.ORDER_TIME_GTC = 0
    mock_mt5.ORDER_FILLING_IOC = 1
    mock_mt5.TRADE_RETCODE_DONE = 10009
    mock_mt5.positions_get.return_value = []
    mock_mt5.symbol_info.return_value = SimpleNamespace(ask=2000.0, bid=1999.8, digits=2)
    mock_mt5.symbol_info_tick.return_value = SimpleNamespace(ask=2000.1, bid=1999.7)
    mock_mt5.order_send.side_effect = [
        SimpleNamespace(retcode=10004),
        SimpleNamespace(retcode=10004),
        SimpleNamespace(retcode=10004),
    ]

    executor = OrderExecutor(connector)
    with patch.object(executor.sizer, "calculate_lot_size", return_value=0.1):
        result = executor.execute_signal(_sample_signal())

    assert result is False
    assert mock_mt5.order_send.call_count == 3
