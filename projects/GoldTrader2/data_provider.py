"""
Adaptive M1 Gold Grid Bot - Data Provider Module
Handles MT5 data fetching and technical indicator calculation
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import MetaTrader5 as mt5
import config
import utils

logger = utils.setup_logging()

class DataProvider:
    """
    Data Provider for fetching and processing market data
    Handles both live MT5 data and historical CSV data
    """
    
    def __init__(self, mode=config.CURRENT_MODE):
        """
        Initialize Data Provider
        mode: 'LIVE' or 'BACKTEST'
        """
        self.mode = mode
        self.logger = logger
        self.connected = False
        
        if self.mode == config.MODE_LIVE:
            self.connect_mt5()
    
    def connect_mt5(self):
        """Connect to MetaTrader 5"""
        if not mt5.initialize():
            self.logger.error(f"MT5 initialization failed: {mt5.last_error()}")
            return False
        
        # Login if credentials provided
        if config.MT5_LOGIN and config.MT5_PASSWORD and config.MT5_SERVER:
            authorized = mt5.login(
                login=config.MT5_LOGIN,
                password=config.MT5_PASSWORD,
                server=config.MT5_SERVER
            )
            if not authorized:
                self.logger.error(f"MT5 login failed: {mt5.last_error()}")
                return False
        
        self.connected = True
        self.logger.info("MT5 connected successfully")
        return True
    
    def disconnect_mt5(self):
        """Disconnect from MetaTrader 5"""
        if self.connected:
            mt5.shutdown()
            self.connected = False
            self.logger.info("MT5 disconnected")
    
    # ========================================
    # DATA FETCHING
    # ========================================
    
    def get_rates(self, symbol, timeframe, count=1000, start_pos=0):
        """
        Get OHLCV data from MT5
        symbol: trading symbol
        timeframe: 'M1', 'M5', 'H1', etc.
        count: number of bars
        start_pos: starting position (0 = most recent)
        Returns: pandas DataFrame
        """
        if self.mode != config.MODE_LIVE or not self.connected:
            raise RuntimeError("MT5 not connected")
        
        # Convert timeframe to MT5 constant
        tf_map = {
            'M1': mt5.TIMEFRAME_M1,
            'M5': mt5.TIMEFRAME_M5,
            'M15': mt5.TIMEFRAME_M15,
            'M30': mt5.TIMEFRAME_M30,
            'H1': mt5.TIMEFRAME_H1,
            'H4': mt5.TIMEFRAME_H4,
            'D1': mt5.TIMEFRAME_D1,
        }
        
        mt5_timeframe = tf_map.get(timeframe)
        if mt5_timeframe is None:
            raise ValueError(f"Invalid timeframe: {timeframe}")
        
        # Fetch rates
        rates = mt5.copy_rates_from_pos(symbol, mt5_timeframe, start_pos, count)
        
        if rates is None or len(rates) == 0:
            self.logger.error(f"Failed to fetch {timeframe} data for {symbol}")
            return pd.DataFrame()
        
        # Convert to DataFrame
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        
        # Rename columns
        df = df.rename(columns={
            'time': 'timestamp',
            'open': 'open',
            'high': 'high',
            'low': 'low',
            'close': 'close',
            'tick_volume': 'volume'
        })
        
        return df[['timestamp', 'open', 'high', 'low', 'close', 'volume']]
    
    def get_m1_data(self, count=500):
        """Get primary timeframe data (M5 — renamed from M1 for backward compatibility)"""
        return self.get_rates(config.SYMBOL, 'M5', count)
    
    def get_m5_data(self, count=500):
        """Get M5 data"""
        return self.get_rates(config.SYMBOL, 'M5', count)
    
    def get_h1_data(self, count=200):
        """Get H1 data (legacy, use get_mtf_data instead)"""
        return self.get_rates(config.SYMBOL, 'H1', count)
    
    def get_mtf_data(self, count=200):
        """Get MTF data (M30 by default, configurable via MTF_TIMEFRAME)"""
        return self.get_rates(config.SYMBOL, config.MTF_TIMEFRAME, count)
    
    def load_csv_data(self, filepath=None):
        """
        Load historical data from CSV
        filepath: path to CSV file (default: from config)
        Returns: pandas DataFrame
        """
        if filepath is None:
            filepath = config.HISTORICAL_DATA_PATH
        
        try:
            df = pd.read_csv(filepath)
            
            # Ensure required columns exist
            required_columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume']
            utils.validate_dataframe(df, required_columns)
            
            # Convert timestamp to datetime
            df['timestamp'] = pd.to_datetime(df['timestamp'])
            
            # Sort by timestamp
            df = df.sort_values('timestamp').reset_index(drop=True)
            
            self.logger.info(f"Loaded {len(df)} rows from {filepath}")
            return df
            
        except Exception as e:
            self.logger.error(f"Failed to load CSV data: {e}")
            return pd.DataFrame()
    
    # ========================================
    # TECHNICAL INDICATORS
    # ========================================
    
    @staticmethod
    def calculate_atr(df, period=14):
        """
        Calculate Average True Range (ATR)
        
        Formula:
        TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)
        ATR_N = (1/N) * Σ TR_i
        
        df: DataFrame with OHLC data
        period: ATR period
        Returns: DataFrame with 'atr' column added
        """
        df = df.copy()
        
        # Calculate True Range
        df['h_l'] = df['high'] - df['low']
        df['h_pc'] = abs(df['high'] - df['close'].shift(1))
        df['l_pc'] = abs(df['low'] - df['close'].shift(1))
        
        df['tr'] = df[['h_l', 'h_pc', 'l_pc']].max(axis=1)
        
        # Calculate ATR using SMA
        df[f'atr_{period}'] = df['tr'].rolling(window=period).mean()
        
        # Clean up intermediate columns
        df = df.drop(['h_l', 'h_pc', 'l_pc', 'tr'], axis=1)
        
        return df
    
    @staticmethod
    def calculate_rsi(df, period=14):
        """
        Calculate Relative Strength Index (RSI)
        
        Formula:
        RSI = 100 - (100 / (1 + RS))
        RS = Average Gain / Average Loss
        
        df: DataFrame with close prices
        period: RSI period
        Returns: DataFrame with 'rsi' column added
        """
        df = df.copy()
        
        # Calculate price changes
        delta = df['close'].diff()
        
        # Separate gains and losses
        gain = delta.where(delta > 0, 0)
        loss = -delta.where(delta < 0, 0)
        
        # Calculate average gain and loss
        avg_gain = gain.rolling(window=period).mean()
        avg_loss = loss.rolling(window=period).mean()
        
        # Calculate RS and RSI
        rs = avg_gain / avg_loss
        df[f'rsi_{period}'] = 100 - (100 / (1 + rs))
        
        return df
    
    @staticmethod
    def calculate_ema(df, period=200):
        """
        Calculate Exponential Moving Average (EMA)
        
        Formula:
        EMA_t = α * Price_t + (1 - α) * EMA_{t-1}
        α = 2 / (period + 1)
        
        df: DataFrame with close prices
        period: EMA period
        Returns: DataFrame with 'ema' column added
        """
        df = df.copy()
        df[f'ema_{period}'] = df['close'].ewm(span=period, adjust=False).mean()
        return df
    
    @staticmethod
    def calculate_adx(df, period=14):
        """
        Calculate Average Directional Index (ADX)
        
        Formula:
        +DM = H_t - H_{t-1} if > 0 and > (L_{t-1} - L_t)
        -DM = L_{t-1} - L_t if > 0 and > (H_t - H_{t-1})
        +DI = 100 * (+DM smoothed / ATR)
        -DI = 100 * (-DM smoothed / ATR)
        DX = 100 * |+DI - -DI| / (+DI + -DI)
        ADX = SMA(DX, period)
        
        df: DataFrame with OHLC data
        period: ADX period
        Returns: DataFrame with 'adx', 'plus_di', 'minus_di' columns added
        """
        df = df.copy()
        
        # Calculate directional movement
        df['up_move'] = df['high'] - df['high'].shift(1)
        df['down_move'] = df['low'].shift(1) - df['low']
        
        df['plus_dm'] = np.where(
            (df['up_move'] > df['down_move']) & (df['up_move'] > 0),
            df['up_move'],
            0
        )
        
        df['minus_dm'] = np.where(
            (df['down_move'] > df['up_move']) & (df['down_move'] > 0),
            df['down_move'],
            0
        )
        
        # Calculate ATR if not already present
        if f'atr_{period}' not in df.columns:
            df = DataProvider.calculate_atr(df, period)
        
        # Smooth DM
        df['plus_dm_smooth'] = df['plus_dm'].rolling(window=period).mean()
        df['minus_dm_smooth'] = df['minus_dm'].rolling(window=period).mean()
        
        # Calculate DI
        df[f'plus_di_{period}'] = 100 * df['plus_dm_smooth'] / df[f'atr_{period}']
        df[f'minus_di_{period}'] = 100 * df['minus_dm_smooth'] / df[f'atr_{period}']
        
        # Calculate DX
        di_sum = df[f'plus_di_{period}'] + df[f'minus_di_{period}']
        di_diff = abs(df[f'plus_di_{period}'] - df[f'minus_di_{period}'])
        df['dx'] = 100 * di_diff / di_sum
        
        # Calculate ADX
        df[f'adx_{period}'] = df['dx'].rolling(window=period).mean()
        
        # Clean up intermediate columns
        df = df.drop(['up_move', 'down_move', 'plus_dm', 'minus_dm', 
                      'plus_dm_smooth', 'minus_dm_smooth', 'dx'], axis=1)
        
        return df
    
    @staticmethod
    def calculate_hurst_exponent(df, window=100):
        """
        Calculate Hurst Exponent to determine market behavior
        
        H < 0.5: Mean-reverting (anti-persistent) - GOOD for grid trading
        H = 0.5: Random walk (Brownian motion)
        H > 0.5: Trending (persistent) - DANGEROUS for counter-trend grid
        
        Formula:
        Uses R/S (Rescaled Range) analysis
        H = log(R/S) / log(n)
        
        df: DataFrame with close prices
        window: lookback period for calculation
        Returns: DataFrame with 'hurst' column added
        """
        df = df.copy()
        
        def hurst(ts):
            """Calculate Hurst exponent for a time series using variance method"""
            try:
                ts = np.asarray(ts)
                n = len(ts)
                
                if n < 20:  # Need minimum data
                    return np.nan
                
                # Use more lags for better estimation
                max_lag = min(n // 2, 50)  # Increased from 20
                lags = np.arange(2, max_lag)
                
                if len(lags) < 5:  # Need at least 5 points for reliable fit
                    return np.nan
                
                # Calculate the array of the variances (more robust method)
                tau = np.zeros(len(lags))
                for i, lag in enumerate(lags):
                    # Calculate standard deviation of lagged differences
                    pp = ts[lag:] - ts[:-lag]
                    std_val = np.std(pp)
                    if std_val <= 0:  # Handle zero variance
                        return np.nan
                    tau[i] = std_val
                
                # Filter out any zeros or negative values
                valid_idx = tau > 0
                if np.sum(valid_idx) < 5:
                    return np.nan
                
                lags_valid = lags[valid_idx]
                tau_valid = tau[valid_idx]
                
                # Linear fit to log-log plot
                log_lags = np.log(lags_valid)
                log_tau = np.log(tau_valid)
                
                # Use polyfit with error handling
                poly = np.polyfit(log_lags, log_tau, 1)
                hurst_exp = poly[0]  # Slope gives Hurst exponent directly
                
                # Clamp to valid range [0, 1]
                hurst_exp = max(0.0, min(1.0, hurst_exp))
                
                return hurst_exp
                
            except Exception:
                return np.nan
        
        # Calculate rolling Hurst exponent with smaller effective window
        # Use min_periods to allow calculation with less data
        min_periods = max(50, window // 2)  # Require at least 50 data points
        df[f'hurst_{window}'] = df['close'].rolling(
            window=window, 
            min_periods=min_periods
        ).apply(hurst, raw=True)  # raw=True for better performance
        
        return df
    
    @staticmethod
    def calculate_bollinger_bands(df, period=20, std_dev=2.0):
        """
        Calculate Bollinger Bands and detect squeeze
        
        BB Upper = SMA + (std_dev × StdDev)
        BB Lower = SMA - (std_dev × StdDev)
        BB Width = (Upper - Lower) / Middle
        
        Squeeze = BB Width < 20th percentile of recent widths
        -> Indicates low volatility, potential breakout coming
        
        df: DataFrame with close prices
        period: BB period
        std_dev: standard deviation multiplier
        Returns: DataFrame with BB columns added
        """
        df = df.copy()
        
        # Calculate middle band (SMA)
        df[f'bb_middle_{period}'] = df['close'].rolling(window=period).mean()
        
        # Calculate standard deviation
        rolling_std = df['close'].rolling(window=period).std()
        
        # Calculate upper and lower bands
        df[f'bb_upper_{period}'] = df[f'bb_middle_{period}'] + (std_dev * rolling_std)
        df[f'bb_lower_{period}'] = df[f'bb_middle_{period}'] - (std_dev * rolling_std)
        
        # Calculate BB Width (normalized)
        df[f'bb_width_{period}'] = (
            (df[f'bb_upper_{period}'] - df[f'bb_lower_{period}']) / 
            df[f'bb_middle_{period}']
        )
        
        # Detect squeeze (width below historical percentile)
        percentile_threshold = df[f'bb_width_{period}'].rolling(
            window=config.BB_SQUEEZE_LOOKBACK
        ).quantile(config.BB_SQUEEZE_PERCENTILE / 100.0)
        
        df[f'bb_squeeze'] = df[f'bb_width_{period}'] < percentile_threshold
        
        return df
    
    @staticmethod
    def calculate_zscore(df, period=20):
        """
        Calculate Z-Score for mean reversion signals
        
        Z-Score = (Price - SMA) / StdDev
        
        |Z| > 2.0: Price is far from mean (high probability reversal)
        |Z| > 2.5: Extreme deviation
        Z > 0: Price above mean (overbought)
        Z < 0: Price below mean (oversold)
        
        df: DataFrame with close prices
        period: lookback period
        Returns: DataFrame with 'zscore' column added
        """
        df = df.copy()
        
        # Calculate rolling mean and std
        rolling_mean = df['close'].rolling(window=period).mean()
        rolling_std = df['close'].rolling(window=period).std()
        
        # Calculate Z-Score
        df[f'zscore_{period}'] = (df['close'] - rolling_mean) / rolling_std
        
        return df
    
    @staticmethod
    def calculate_stochastic(df, k_period=14, d_period=3):
        """
        Calculate Stochastic Oscillator
        
        %K = 100 * (Close - Low_N) / (High_N - Low_N)
        %D = SMA(%K, d_period)
        
        Indicators:
        %K < 20: Oversold (potential BUY)
        %K > 80: Overbought (potential SELL)
        %K crosses %D: Signal
        
        df: DataFrame with OHLC data
        k_period: %K period
        d_period: %D smoothing period
        Returns: DataFrame with stochastic columns added
        """
        df = df.copy()
        
        # Calculate rolling high and low
        rolling_high = df['high'].rolling(window=k_period).max()
        rolling_low = df['low'].rolling(window=k_period).min()
        
        # Calculate %K
        df[f'stoch_k_{k_period}'] = 100 * (
            (df['close'] - rolling_low) / (rolling_high - rolling_low)
        )
        
        # Calculate %D (SMA of %K)
        df[f'stoch_d_{d_period}'] = df[f'stoch_k_{k_period}'].rolling(
            window=d_period
        ).mean()
        
        return df

    
    @staticmethod
    def calculate_all_indicators(df):
        """
        Calculate all indicators needed for ML features and regime detection
        df: DataFrame with OHLC data
        Returns: DataFrame with all indicators
        """
        # Original indicators
        df = DataProvider.calculate_atr(df, config.FEATURE_ATR_SHORT_PERIOD)
        df = DataProvider.calculate_atr(df, config.FEATURE_ATR_LONG_PERIOD)
        df = DataProvider.calculate_rsi(df, config.FEATURE_RSI_PERIOD)
        df = DataProvider.calculate_ema(df, config.FEATURE_EMA_PERIOD)
        df = DataProvider.calculate_adx(df, config.FEATURE_ADX_PERIOD)
        
        # FAST TREND DETECTION indicators (NEW)
        fast_adx_period = getattr(config, 'FAST_ADX_PERIOD', 7)
        fast_ema_period = getattr(config, 'FAST_EMA_PERIOD', 9)
        medium_ema_period = getattr(config, 'MEDIUM_EMA_PERIOD', 21)
        
        # Fast ADX for quicker trend detection
        if fast_adx_period != config.FEATURE_ADX_PERIOD:
            df = DataProvider.calculate_adx(df, fast_adx_period)
        
        # Fast and Medium EMA for crossover detection
        df = DataProvider.calculate_ema(df, fast_ema_period)
        df = DataProvider.calculate_ema(df, medium_ema_period)
        
        # Price Momentum (rate of change)
        momentum_period = getattr(config, 'MOMENTUM_PERIOD', 5)
        df[f'momentum_{momentum_period}'] = (df['close'] - df['close'].shift(momentum_period)) / df['close'].shift(momentum_period) * 100
        
        # EMA separation (for trend strength)
        df['ema_separation'] = (df[f'ema_{fast_ema_period}'] - df[f'ema_{medium_ema_period}']) / df['close'] * 100
        
        # Price position relative to fast EMA
        df['price_vs_fast_ema'] = (df['close'] - df[f'ema_{fast_ema_period}']) / df[f'atr_{config.FEATURE_ATR_SHORT_PERIOD}']
        
        # New enhanced indicators
        df = DataProvider.calculate_hurst_exponent(df, config.HURST_WINDOW)
        df = DataProvider.calculate_bollinger_bands(df, config.BB_PERIOD, config.BB_STD_DEV)
        df = DataProvider.calculate_zscore(df, config.ZSCORE_PERIOD)
        df = DataProvider.calculate_stochastic(df, config.STOCH_K_PERIOD, config.STOCH_D_PERIOD)
        
        return df
    
    # ========================================
    # FEATURE ENGINEERING FOR ML
    # ========================================
    
    @staticmethod
    def create_ml_features(df):
        """
        Create ML features from OHLCV + indicators
        
        Features:
        1. ATR Ratio: ATR_short / ATR_long
        2. RSI Momentum: RSI_14
        3. Price vs EMA: (Close - EMA_200) / ATR_14
        4. Range Ratio: (H_4h - L_4h) / (ATR_14 * 240)
        5. Volume Ratio: Vol_current / SMA(Vol, 20)
        6. Hour of Day: sin/cos encoding
        7. Day of Week: sin/cos encoding
        
        df: DataFrame with indicators
        Returns: DataFrame with ML features
        """
        df = df.copy()
        
        # Ensure all indicators are calculated
        if f'atr_{config.FEATURE_ATR_SHORT_PERIOD}' not in df.columns:
            df = DataProvider.calculate_all_indicators(df)
        
        # 1. ATR Ratio
        df['atr_ratio'] = (
            df[f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'] / 
            df[f'atr_{config.FEATURE_ATR_LONG_PERIOD}']
        )
        
        # 2. RSI Momentum
        df['rsi_momentum'] = df[f'rsi_{config.FEATURE_RSI_PERIOD}']
        
        # 3. Price vs EMA (normalized by ATR)
        df['price_vs_ema'] = (
            (df['close'] - df[f'ema_{config.FEATURE_EMA_PERIOD}']) / 
            df[f'atr_{config.FEATURE_ATR_SHORT_PERIOD}']
        )
        
        # 4. Range Ratio (4-hour high-low range normalized)
        # Calculate 4-hour high/low from M5 data (48 candles = 4 hours)
        df['high_4h'] = df['high'].rolling(window=48).max()
        df['low_4h'] = df['low'].rolling(window=48).min()
        df['range_ratio'] = (
            (df['high_4h'] - df['low_4h']) / 
            (df[f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'] * 48)
        )
        
        # 5. Volume Ratio
        df['volume_sma'] = df['volume'].rolling(window=20).mean()
        df['volume_ratio'] = df['volume'] / df['volume_sma']
        
        # 6. Hour of Day (cyclical encoding)
        df['hour'] = df['timestamp'].dt.hour
        df['hour_sin'] = np.sin(2 * np.pi * df['hour'] / 24)
        df['hour_cos'] = np.cos(2 * np.pi * df['hour'] / 24)
        
        # 7. Day of Week (cyclical encoding, 0=Monday)
        df['day_of_week'] = df['timestamp'].dt.dayofweek
        df['dow_sin'] = np.sin(2 * np.pi * df['day_of_week'] / 5)
        df['dow_cos'] = np.cos(2 * np.pi * df['day_of_week'] / 5)
        
        # Drop intermediate columns
        df = df.drop(['high_4h', 'low_4h', 'volume_sma', 'hour', 'day_of_week'], axis=1)
        
        return df
    
    # ========================================
    # DATA AGGREGATION
    # ========================================
    
    @staticmethod
    def resample_to_higher_timeframe(df, timeframe='5T'):
        """
        Resample M1 data to higher timeframe
        df: M1 DataFrame
        timeframe: '5T' for M5, '1H' for H1, etc.
        Returns: Resampled DataFrame
        """
        df = df.copy()
        df = df.set_index('timestamp')
        
        # Resample OHLCV
        resampled = df.resample(timeframe).agg({
            'open': 'first',
            'high': 'max',
            'low': 'min',
            'close': 'last',
            'volume': 'sum'
        })
        
        resampled = resampled.reset_index()
        return resampled
    
    def __del__(self):
        """Cleanup on object destruction"""
        if hasattr(self, 'connected') and self.connected:
            self.disconnect_mt5()


# ========================================
# MAIN - Test data provider
# ========================================
if __name__ == "__main__":
    print("Testing Data Provider...")
    
    # Test with BACKTEST mode
    dp = DataProvider(mode=config.MODE_BACKTEST)
    
    # Create sample data
    dates = pd.date_range(start='2024-01-01', periods=1000, freq='1min')
    sample_data = pd.DataFrame({
        'timestamp': dates,
        'open': 2000 + np.random.randn(1000).cumsum() * 0.5,
        'high': 2001 + np.random.randn(1000).cumsum() * 0.5,
        'low': 1999 + np.random.randn(1000).cumsum() * 0.5,
        'close': 2000 + np.random.randn(1000).cumsum() * 0.5,
        'volume': np.random.randint(100, 1000, 1000)
    })
    
    print(f"Sample data: {len(sample_data)} rows")
    
    # Test indicators
    print("\nCalculating indicators...")
    data_with_indicators = dp.calculate_all_indicators(sample_data)
    print(f"Columns: {data_with_indicators.columns.tolist()}")
    
    # Test ML features
    print("\nCreating ML features...")
    data_with_features = dp.create_ml_features(data_with_indicators)
    print(f"ML Features: {data_with_features.columns.tolist()}")
    
    # Display sample
    print("\nSample row with all features:")
    print(data_with_features.iloc[-1])
    
    print("\n✓ Data Provider tested successfully")
