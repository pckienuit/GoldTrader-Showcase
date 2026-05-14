import pandas as pd
import numpy as np

def calculate_ema(data: pd.Series, period: int) -> pd.Series:
    """Calculate Exponential Moving Average."""
    return data.ewm(span=period, adjust=False).mean()

def calculate_rsi(data: pd.Series, period: int = 14) -> pd.Series:
    """Calculate Relative Strength Index."""
    delta = data.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def calculate_stochastic(high: pd.Series, low: pd.Series, close: pd.Series, k_period: int = 14, d_period: int = 3) -> tuple[pd.Series, pd.Series]:
    """Calculate Stochastic Oscillator (%K and %D)."""
    lowest_low = low.rolling(window=k_period).min()
    highest_high = high.rolling(window=k_period).max()
    
    stoch_k = 100 * ((close - lowest_low) / (highest_high - lowest_low))
    stoch_d = stoch_k.rolling(window=d_period).mean()
    
    return stoch_k, stoch_d

def calculate_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Calculate Average True Range."""
    tr1 = high - low
    tr2 = abs(high - close.shift())
    tr3 = abs(low - close.shift())
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    
    # Use Wilder's smoothing (RMA) for standard MT5 ATR
    atr = tr.ewm(alpha=1/period, adjust=False).mean()
    return atr

def calculate_atr_ratio(atr: pd.Series, close: pd.Series) -> pd.Series:
    """Calculate ratio of ATR to price for adaptive calculations."""
    return atr / close

def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    """Calculate Intraday Volume Weighted Average Price."""
    # Group by date for intraday VWAP
    # We assume 'time' is the datetime index or column
    # For now, we compute a rolling VWAP or daily VWAP
    # Just standard rolling VWAP for simplicity if 'time' is index
    
    q = df['volume']
    p = (df['high'] + df['low'] + df['close']) / 3
    
    # Calculate daily cumulative VWAP
    if 'time' in df.columns:
        date_group = df['time'].dt.date
    else:
        date_group = df.index.date
        
    vwap = (p * q).groupby(date_group).cumsum() / q.groupby(date_group).cumsum()
    return pd.Series(vwap, index=df.index)

def calculate_bollinger_bands(close: pd.Series, period: int = 20, std_dev: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Calculate Bollinger Bands (Lower, Middle, Upper)."""
    middle = close.rolling(window=period).mean()
    std = close.rolling(window=period).std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    return lower, middle, upper

def prepare_indicators(df: pd.DataFrame, timeframes_params: dict = None) -> pd.DataFrame:
    """
    Compute all required indicators in a vectorized way on the historical data dataframe.
    """
    df_out = df.copy()
    
    # Example computation combining everything. 
    # Usually strategies request specific params.
    close = df_out['close']
    high = df_out['high']
    low = df_out['low']
    
    df_out['ema_9'] = calculate_ema(close, 9)
    df_out['ema_14'] = calculate_ema(close, 14)
    df_out['ema_28'] = calculate_ema(close, 28)
    df_out['ema_50'] = calculate_ema(close, 50)
    
    df_out['rsi_14'] = calculate_rsi(close, 14)
    
    df_out['stoch_k'], df_out['stoch_d'] = calculate_stochastic(high, low, close)
    
    df_out['atr_14'] = calculate_atr(high, low, close, 14)
    df_out['atr_ratio'] = calculate_atr_ratio(df_out['atr_14'], close)
    
    df_out['atr_7'] = calculate_atr(high, low, close, 7)
    df_out['atr_21'] = calculate_atr(high, low, close, 21)
    df_out['atr_50'] = calculate_atr(high, low, close, 50)
    
    df_out['vwap'] = calculate_vwap(df_out)
    
    df_out['bb_lower'], df_out['bb_middle'], df_out['bb_upper'] = calculate_bollinger_bands(close, 20, 2.0)
    
    return df_out
