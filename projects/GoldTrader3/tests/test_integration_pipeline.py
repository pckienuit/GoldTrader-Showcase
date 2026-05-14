from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from analysis.indicators import prepare_indicators
from analysis.market_classifier import MarketClassifier
from execution.order_executor import OrderExecutor
from strategies.range_fade import RangeFade


def _build_candles(rows: int = 120) -> pd.DataFrame:
    times = pd.date_range("2026-01-01", periods=rows, freq="min")
    base = 2000 + np.sin(np.linspace(0, 6, rows))

    df = pd.DataFrame(
        {
            "time": times,
            "open": base,
            "high": base + 0.6,
            "low": base - 0.6,
            "close": base + 0.1,
            "tick_volume": np.full(rows, 200),
            "volume": np.full(rows, 200),
            "spread": np.full(rows, 15),
        }
    )
    return df


@patch("execution.order_executor.mt5")
def test_full_pipeline_candles_to_order(mock_mt5):
    candles = _build_candles()
    df = prepare_indicators(candles)

    # Force a deterministic RangeFade BUY setup on the latest bars.
    prev_idx = df.index[-2]
    cur_idx = df.index[-1]

    df.at[prev_idx, "rsi_14"] = 30.0
    df.at[cur_idx, "rsi_14"] = 32.0
    df.at[cur_idx, "low"] = 1998.0
    df.at[cur_idx, "open"] = 1998.5   # bullish candle: close (1999.5) > open (1998.5)
    df.at[cur_idx, "close"] = 1999.5
    df.at[cur_idx, "vwap"] = 2005.0
    df.at[cur_idx, "bb_lower"] = 1999.0
    df.at[cur_idx, "bb_upper"] = 2010.0
    df.at[cur_idx, "high"] = 2000.2

    # Force sideway/ranging classification for activation.
    df.at[cur_idx, "atr_7"] = 0.4
    df.at[cur_idx, "atr_21"] = 1.0
    df.at[cur_idx, "atr_50"] = 1.2
    df.at[cur_idx, "atr_ratio"] = 0.0012
    df.at[cur_idx, "ema_9"] = 2000.0
    df.at[cur_idx, "ema_50"] = 2000.1

    classifier = MarketClassifier()
    with patch.object(classifier.fuzzy_engine, "evaluate", return_value=("ranging", 0.91)):
        market = classifier.classify(df)

    strategy = RangeFade()
    with patch.object(strategy, '_is_allowed_session', return_value=True):
        assert strategy.should_activate(market) is True
        signal = strategy.analyze(df, market)
    assert signal is not None
    assert signal.action == "BUY"

    connector = MagicMock()
    connector.ensure_connection.return_value = True

    mock_mt5.ORDER_TYPE_BUY = 0
    mock_mt5.ORDER_TYPE_SELL = 1
    mock_mt5.TRADE_ACTION_DEAL = 1
    mock_mt5.ORDER_TIME_GTC = 0
    mock_mt5.ORDER_FILLING_IOC = 1
    mock_mt5.TRADE_RETCODE_DONE = 10009

    mock_mt5.positions_get.return_value = []
    mock_mt5.symbol_info.return_value = SimpleNamespace(ask=2000.0, bid=1999.9, digits=2)
    mock_mt5.order_send.return_value = SimpleNamespace(retcode=10009, order=123456)

    executor = OrderExecutor(connector)
    with patch.object(executor.sizer, "calculate_lot_size", return_value=0.10):
        ok = executor.execute_signal(signal)

    assert ok is True
    assert mock_mt5.order_send.called
