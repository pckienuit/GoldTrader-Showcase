import pytest
import pandas as pd
from unittest.mock import MagicMock, patch
from strategies.range_fade import RangeFade

@pytest.fixture
def mock_config():
    with patch("strategies.range_fade.config") as mock:
        mock.strategies.range_fade.model_dump.return_value = {
            "enabled": True,
            "session_filter": ["ASIA", "EARLY_EU"],
        }
        mock.sl_tp.atr_sl_multiplier = 1.5
        mock.sl_tp.atr_tp_multiplier = 2.0
        mock.sl_tp.min_rr_ratio = 1.0
        yield mock

@pytest.fixture
def strategy(mock_config):
    return RangeFade()

def test_should_activate_ok(strategy):
    classification = {'market_state': 'ranging', 'ensemble_bias': 'calm'}
    with patch.object(strategy, '_is_allowed_session', return_value=True):
        assert strategy.should_activate(classification) is True


def test_should_activate_no(strategy):
    classification = {'market_state': 'strong_trend', 'ensemble_bias': 'trend'}
    with patch.object(strategy, '_is_allowed_session', return_value=True):
        assert strategy.should_activate(classification) is False

def test_analyze_buy_signal(strategy):
    # Arrange
    rows = [
        {
            'open': 2011.0, 'low': 2010.0, 'high': 2013.0, 'close': 2011.0,
            'atr_14': 2.0, 'rsi_14': 50, 'vwap': 2010.0,
            'bb_upper': 2020.0, 'bb_lower': 2000.0,
        }
    ] * 18
    rows.append(
        {
            'open': 2003.0, 'low': 2000.0, 'high': 2006.0, 'close': 2005.0,
            'atr_14': 2.0, 'rsi_14': 30, 'vwap': 2010.0,
            'bb_upper': 2020.0, 'bb_lower': 2002.0,
        }
    )
    rows.append(
        {
            'open': 2001.5,  # bullish: close (2002) > open (2001.5)
            'low': 2001.0, 'high': 2003.0, 'close': 2002.0,
            'atr_14': 2.0, 'rsi_14': 32, 'vwap': 2010.0,
            'bb_upper': 2020.0, 'bb_lower': 2002.0,
        }
    )
    df = pd.DataFrame(rows)
    # Last bar meets buy criteria; previous bar has RSI lower than current.
    
    classification = {}
    
    # Act
    with patch.object(strategy, '_is_allowed_session', return_value=True):
        signal = strategy.analyze(df, classification)

    # Assert
    assert signal is not None
    assert signal.action == "BUY"
    assert signal.price == 2002.0

def test_analyze_no_signal(strategy):
    # Arrange
    df = pd.DataFrame([
        {'open': 2012.0, 'low': 2010.0, 'high': 2015.0, 'close': 2012.0,
         'atr_14': 2.0, 'rsi_14': 50, 'vwap': 2010.0,
         'bb_upper': 2020.0, 'bb_lower': 2000.0}
    ] * 20)

    classification = {}

    # Act
    with patch.object(strategy, '_is_allowed_session', return_value=True):
        signal = strategy.analyze(df, classification)

    # Assert
    assert signal is None
