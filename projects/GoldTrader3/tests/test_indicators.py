import pandas as pd
import numpy as np
import pytest
from analysis.indicators import calculate_ema, calculate_rsi, calculate_atr, calculate_vwap, calculate_bollinger_bands, prepare_indicators

@pytest.fixture
def sample_data():
    """Create a sample OHLCV dataframe for testing indicators."""
    np.random.seed(42)
    dates = pd.date_range(start="2024-01-01 00:00:00", periods=100, freq='1min')
    df = pd.DataFrame({
        'time': dates,
        'open': np.linspace(2000, 2010, 100) + np.random.normal(0, 1, 100),
        'high': np.linspace(2002, 2012, 100) + np.random.normal(0, 1, 100),
        'low': np.linspace(1998, 2008, 100) + np.random.normal(0, 1, 100),
        'close': np.linspace(2000, 2010, 100) + np.random.normal(0, 1, 100),
        'volume': np.random.randint(100, 1000, 100)
    })
    
    # Ensure High is max and Low is min for valid ATR/Stoch calculations
    df['high'] = df[['open', 'high', 'close']].max(axis=1) + 0.1
    df['low'] = df[['open', 'low', 'close']].min(axis=1) - 0.1
    return df

def test_calculate_ema(sample_data):
    ema = calculate_ema(sample_data['close'], period=9)
    assert len(ema) == 100
    assert not ema.isna().all()
    # Simple check: EMA should roughly track the asset's linear path
    assert 1990 <= ema.iloc[-1] <= 2020

def test_calculate_rsi(sample_data):
    rsi = calculate_rsi(sample_data['close'], period=14)
    # The first 14 values will be NaN, checking the 15th
    assert pd.isna(rsi.iloc[13]) or not pd.isna(rsi.iloc[14])
    # RSI must be strictly contained in [0, 100]
    valid_rsi = rsi.dropna()
    assert (valid_rsi >= 0).all() and (valid_rsi <= 100).all()

def test_calculate_atr(sample_data):
    atr = calculate_atr(sample_data['high'], sample_data['low'], sample_data['close'], period=14)
    assert not atr.isna().all()
    # ATR cannot be negative
    valid_atr = atr.dropna()
    assert (valid_atr > 0).all()

def test_calculate_bollinger_bands(sample_data):
    lower, middle, upper = calculate_bollinger_bands(sample_data['close'], period=20, std_dev=2.0)
    
    # Validations on the last index (it should be fully warmed up)
    assert not pd.isna(lower.iloc[-1])
    assert not pd.isna(middle.iloc[-1])
    assert not pd.isna(upper.iloc[-1])
    
    assert upper.iloc[-1] >= middle.iloc[-1] >= lower.iloc[-1]

def test_prepare_indicators(sample_data):
    df_out = prepare_indicators(sample_data.copy())
    
    # Check all requested columns exist
    expected_cols = [
        'ema_9', 'ema_14', 'ema_28', 'ema_50',
        'rsi_14', 'stoch_k', 'stoch_d',
        'atr_14', 'atr_ratio', 'atr_7', 'atr_21', 'atr_50',
        'vwap', 'bb_lower', 'bb_middle', 'bb_upper'
    ]
    
    for col in expected_cols:
        assert col in df_out.columns, f"Missing output indicator column: {col}"
        
    assert len(df_out) == len(sample_data)
