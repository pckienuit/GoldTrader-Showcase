"""
Adaptive M5 Gold Grid Bot - Configuration Module
Centralized configuration for all system parameters
"""

from datetime import time

# ========================================
# SYSTEM MODE
# ========================================
MODE_BACKTEST = "BACKTEST"
MODE_LIVE = "LIVE"
CURRENT_MODE = MODE_LIVE  # Toggle this to switch modes

# ========================================
# ACCOUNT SETTINGS
# ========================================
INITIAL_BALANCE = 10000.0  # Starting capital in USD
MAGIC_NUMBER = 987654  # Unique identifier for this bot's orders

# MT5 Account Credentials (only used in LIVE mode)
# IMPORTANT: Set these values before running live!
MT5_LOGIN = 12345678  # Replace with your MT5 account number
MT5_PASSWORD = "your_password"  # Replace with your password
MT5_SERVER = "Broker-Server"  # Replace with broker server name (e.g., "Exness-MT5Trial6")

# ========================================
# TRADING PARAMETERS
# ========================================
SYMBOL = "XAUUSD"
TIMEFRAME_M1 = "M1"
TIMEFRAME_M5 = "M5"
TIMEFRAME_M15 = "M15"
TIMEFRAME_H1 = "H1"

# ========================================
# VOLATILITY ENSEMBLE (Replaces unreliable ML prediction)
# ========================================
# Use ensemble of volatility measures instead of ML prediction
VOLATILITY_ENSEMBLE_ENABLED = True
VOLATILITY_ENSEMBLE_FALLBACK_ONLY = False  # True = only use when ML fails, False = always use

# Ensemble components weights (will be adapted based on accuracy)
VOL_ENSEMBLE_ATR_SHORT_WEIGHT = 0.35   # ATR-14 weight
VOL_ENSEMBLE_ATR_LONG_WEIGHT = 0.20    # ATR-50 weight  
VOL_ENSEMBLE_STD_WEIGHT = 0.15         # Rolling StdDev weight
VOL_ENSEMBLE_PARKINSON_WEIGHT = 0.15   # Parkinson (High-Low) weight
VOL_ENSEMBLE_GARMAN_KLASS_WEIGHT = 0.15  # Garman-Klass (OHLC) weight

# Adaptive weight learning
VOL_ENSEMBLE_ADAPTIVE_LEARNING = True  # Online learning for weights

# ========================================
# ONLINE LEARNING ENGINE
# ========================================
ONLINE_LEARNING_ENABLED = True  # Master switch for online learning
ONLINE_LEARNING_CONSERVATIVE_MODE = False  # True = slower learning rates for safety

# Layer 1: Online Volatility Learning (ACTIVE - 5 extensions)
ONLINE_VOLATILITY_ENABLED = True
ONLINE_VOLATILITY_UPDATE_FREQUENCY = 10  # Update weights every N trades
ONLINE_VOLATILITY_LEARNING_RATE = 0.05 if not locals().get('ONLINE_LEARNING_CONSERVATIVE_MODE') else 0.03

# Model persistence
ONLINE_MODEL_SAVE_FREQUENCY = 50
ONLINE_VOLATILITY_MODEL_PATH = "models/online_volatility_learner.json"
VOL_ENSEMBLE_ADAPTIVE_WEIGHTS = True   # Learn optimal weights from prediction accuracy
VOL_ENSEMBLE_WEIGHT_LOOKBACK = 100     # Bars to lookback for weight optimization

# ========================================
# MODEL DRIFT PROTECTION (NEW)
# ========================================
# Kill switch: Halt trading when model drift is critical
DRIFT_KILL_SWITCH_ENABLED = True
DRIFT_KILL_SWITCH_THRESHOLD = 3.0    # Halt when actual/predicted ATR ratio > 3x
DRIFT_CONSECUTIVE_WARNINGS = 3       # Halt after 3 consecutive drift warnings
DRIFT_AUTO_PAUSE_MINUTES = 30        # Auto-resume after 30 minutes
DRIFT_REDUCE_LOT_ON_RESUME = 0.5     # Reduce lot size to 50% when resuming
# Unprotected position handling
MAX_UNPROTECTED_POSITION_SECONDS = 60  # Close position if no SL after 60 seconds

# ========================================
# CLOUD REPORTING (Supabase)
# ========================================
CLOUD_REPORTING_ENABLED = True  # Enable real-time monitoring via Supabase
CLOUD_SYNC_INTERVAL_SECONDS = 10  # Bot status sync interval (10s for responsiveness)
CLOUD_BATCH_TRADES = False  # Send trades immediately (not batched)

# ========================================
# RISK MANAGEMENT
# ========================================
# Initial risk per trade
BASE_RISK_PERCENT = 0.5  # Ultra-conservative for M1 grid (reduced from 1.0%)

# Minimum lot size enforcement
MIN_LOT_SIZE = 0.01  # Force minimum lot size (never go below this)

# De-leverage thresholds
DELEVERAGE_MULTIPLIER = 1.5  # When balance >= 1.5x initial (was 2.0x)
DELEVERAGE_RISK_PERCENT = 0.3  # Ultra-conservative after de-leverage (reduced from 0.5%)

# Profit protection (new)
PROFIT_LOCK_MULTIPLIER = 1.8  # Lock profit at 1.8x initial balance
PROFIT_LOCK_STOP_PERCENT = 40.0  # Stop if equity drops 40% from peak after profit lock

# Global equity stop loss
EQUITY_STOP_LOSS_PERCENT = 25  # Stop at 25% loss from initial balance

# Maximum positions - SEPARATE limits for Grid and Trend Following
MAX_CONCURRENT_POSITIONS = 5  # Total max (Grid + TF combined) for safety
MAX_GRID_POSITIONS = 2        # Max Grid positions (reduced from 2 - Grid losing money)
MAX_TREND_FOLLOW_POSITIONS = 3  # Max TF positions (increased - TF is profitable)
MAX_PENDING_ORDERS = 2        # Max pending orders for Grid (reduced from 6)

# ========================================
# GRID PARAMETERS
# ========================================
# ATR-BASED DYNAMIC PARAMETERS (Flexible Bot - Phase 2: Fully Adaptive)
# Grid step, SL, and TP scale with volatility. Clamps are ATR-relative,
# so they adapt automatically as gold price (and ATR) rises over time.
ATR_BASED_GRID_ENABLED = True  # Master switch for ATR-driven parameters

# Grid Step: ATR × multiplier
GRID_STEP_ATR_MULT = 0.4       # Grid step = ATR × 0.4
GRID_STEP_MIN_ATR_MULT = 0.08  # Floor = ATR × 0.08 (adaptive minimum)
GRID_STEP_MAX_ATR_MULT = 1.2   # Ceiling = ATR × 1.2 (adaptive maximum)
GRID_STEP_MIN = 25             # Absolute floor (pips) — safety net for very low ATR
GRID_STEP_MAX = 2000            # Absolute ceiling (pips) — safety net, rarely hit

# Grid SL: ATR × multiplier
GRID_SL_ATR_MULT = 0.8         # SL = ATR × 0.8
GRID_SL_MIN_ATR_MULT = 0.3     # Floor = ATR × 0.3 (never too tight)
GRID_SL_MAX_ATR_MULT = 1.5     # Ceiling = ATR × 1.5 (never too wide)
GRID_SL_MIN = 40               # Absolute floor (pips) — safety net
GRID_SL_MAX = 5000              # Absolute ceiling (pips) — safety net, rarely hit

# Grid TP: ATR × multiplier
GRID_TP_ATR_MULT = 1.0         # TP = ATR × 1.0 (R:R ~1:1.25)
GRID_TP_MIN_ATR_MULT = 0.4     # Floor = ATR × 0.4 (never too small)
GRID_TP_MAX_ATR_MULT = 2.5     # Ceiling = ATR × 2.5 (never too wide)
GRID_TP_MIN = 50               # Absolute floor (pips) — safety net
GRID_TP_MAX = 10000             # Absolute ceiling (pips) — safety net, rarely hit

# Minimum Hold Time Filter (prevents <1min scalp losses)
MIN_HOLD_TIME_SECONDS = 60     # Don't close positions opened <60s ago (except SL hit)
MIN_HOLD_TIME_ENABLED = True   # Enable minimum hold time filter

# Near-Fill Intelligence: Smart threshold based on grid step
NEAR_FILL_ATR_MULT = 0.06      # Near-fill = ATR × 0.06 (~15% of grid step)
NEAR_FILL_MIN = 4              # Minimum near-fill threshold (pips)
NEAR_FILL_MAX = 15             # Maximum near-fill threshold (pips)

# Legacy parameters (kept for backward compatibility when ATR_BASED_GRID_ENABLED=False)
BASE_GRID_STEP_PIPS = 30       # Scaled for M5 (was 20 for M1)
MIN_GRID_STEP_PIPS = 15        # Minimum grid spacing for M5
MAX_GRID_STEP_PIPS = 150       # Maximum for high volatility on M5
BASELINE_ATR = 1.5             # Default baseline ATR for XAUUSD
BASE_TP_PIPS = 80              # Proportional to 100 pip grid (maintains 0.8 ratio)
TP_MULTIPLIER_LOW_VOL = 1.3    # Increased from 1.2
TP_MULTIPLIER_HIGH_VOL = 0.9   # Increased from 0.8
BASE_SL_PIPS = 80              # Base stop loss for grid trades (scaled for M5)

# ========================================
# POSITION MANAGEMENT
# ========================================
# Breakeven settings (BASE values - will be overridden by AdaptiveParameterEngine)
BREAKEVEN_TRIGGER_PIPS = 25  # Move SL to BE after +25 pips profit (scaled for M5)
BREAKEVEN_LOCK_PIPS = 12  # Lock in 12 pips profit when moving to BE (scaled for M5)

# Adaptive BE boundaries (learning engine will adjust within these limits)
BREAKEVEN_TRIGGER_MIN = 15
BREAKEVEN_TRIGGER_MAX = 60
BREAKEVEN_LOCK_MIN = 8
BREAKEVEN_LOCK_MAX = 30

# Trailing stop settings (scaled for M5)
TRAILING_STOP_ACTIVATION_PIPS = 40  # Start trailing after +40 pips (scaled for M5)
TRAILING_STOP_DISTANCE_PIPS = 20  # Trail at 20 pips from current price (scaled for M5)
TRAILING_UPDATE_FREQUENCY_CANDLES = 1  # Update trailing SL every M1 candle for responsiveness

# ========================================
# PENDING ORDER TRAILING (M1 Optimized)
# ========================================
TRAILING_PENDING_ENABLED = False  # Disabled for M1 (not needed, orders refresh frequently)
TRAILING_UPDATE_FREQUENCY = 5  # Update pending orders every 5 M1 candles if enabled

# ========================================
# NEAR FILL MECHANISM (Grid Mode)
# ========================================
# When price gets close to pending order, execute as market order
# This prevents missing fills due to spread widening or fast moves
NEAR_FILL_ENABLED = True  # Enable near-fill for pending orders
NEAR_FILL_THRESHOLD_PIPS = 8.0  # Execute when price within 8 pips of pending order (scaled M5)
NEAR_FILL_CHECK_INTERVAL = 2  # Check every 2 iterations (~10 seconds)

# ========================================
# ML MODEL SETTINGS
# ========================================
# Model type - Choose between V1 (RandomForest) or V2 (LightGBM)
# V1: More stable, slightly better R² (0.35)
# V2: Faster on CPU, uses LightGBM (R² 0.22)
ML_MODEL_VERSION = "V2"  # Options: "V1" (RandomForest), "V2" (LightGBM)
ML_MODEL_TYPE = "RandomForest"  # Legacy - kept for backward compatibility

# Feature engineering
FEATURE_ATR_SHORT_PERIOD = 14
FEATURE_ATR_LONG_PERIOD = 50
FEATURE_RSI_PERIOD = 14
FEATURE_EMA_PERIOD = 200
FEATURE_ADX_PERIOD = 14

# Prediction settings (optimized for M5 trading)
PREDICTION_HORIZON_HOURS = 2  # Predict ATR for next 2 hours
PREDICTION_HORIZON_CANDLES = PREDICTION_HORIZON_HOURS * 12  # 24 M5 candles

# Training data
MIN_TRAINING_SAMPLES = 5000  # Minimum samples required for training (reduced for faster training)
RETRAIN_FREQUENCY_DAYS = 3  # Retrain model every 3 days (M1 needs faster adaptation)

# Pure Live Training Settings
LIVE_TRAINING_ENABLED = True           # Enable pure live training (use live trades instead of backtest)
LIVE_TRAINING_MIN_TRADES = 100         # Minimum live trades required before using live training
LIVE_TRAINING_FALLBACK_BACKTEST = True # Fallback to backtest data if not enough live trades
LIVE_TRADE_HISTORY_PATH = "logs/live_trade_history.jsonl"  # Path to live trade history

# Model Quality Thresholds (Anti-Overfitting)
MIN_ACCEPTABLE_TEST_R2 = 0.0           # Minimum Test R² to accept model (negative = worse than mean)
MAX_TRAIN_TEST_R2_GAP = 0.6            # Maximum gap between Train R² and Test R² (overfitting indicator)
SAMPLES_PER_TRADE_RATIO = 50           # Max M1 samples per live trade (prevents data inflation)

# Model persistence
MODEL_SAVE_PATH = "models/ml_regime_model.pkl"
SCALER_SAVE_PATH = "models/ml_scaler.pkl"

# ========================================
# ENHANCED REGIME DETECTION SETTINGS
# ========================================
# ADX Multi-tier Thresholds
REGIME_ADX_SIDEWAYS_MAX = 20        # Below this = SIDEWAYS (best for grid)
REGIME_ADX_SIDEWAYS_HYSTERESIS = 18 # Switch back to SIDEWAYS only when ADX < 18 (prevents oscillation)
REGIME_ADX_MILD_TREND_MAX = 25      # 20-25 = MILD_TREND (grid with caution)
REGIME_ADX_TRENDING_MAX = 40        # 25-40 = TRENDING (trend following only)
REGIME_ADX_STRONG_TREND_MIN = 40    # Above 40 = STRONG_TREND (pause grid)

# FAST REGIME CHECK SETTINGS (optimized for M5)
FAST_REGIME_CHECK_ENABLED = True       # Enable lightweight fast regime checking
FAST_REGIME_CHECK_ITERATIONS = 60      # Check every 60 iterations (60 * 5s = 5 minutes, aligned with M5 candle)
ML_PARAMS_UPDATE_SECONDS = 300         # Full ML update every 5 minutes (aligned with M5 candle)
REGIME_DEBOUNCE_MINUTES = 5            # Hold regime for 5 minutes minimum (1 M5 candle)

# REGIME CHANGE CONFIRMATION (Flexible Bot - Phase 1)
# Don't exit TF positions immediately on regime change - wait and confirm
REGIME_GRACE_PERIOD_ENABLED = True     # Enable grace period for TF positions
REGIME_GRACE_PERIOD_CANDLES = 3        # Wait 3 M1 candles before exiting TF on regime change
REGIME_GRACE_EXIT_IF_LOSS = True       # Exit immediately if position in loss during grace period

# FAST TREND DETECTION - For faster regime response
FAST_ADX_PERIOD = 7                 # Fast ADX for quick trend detection (standard=14)
FAST_EMA_PERIOD = 9                 # Fast EMA for momentum
MEDIUM_EMA_PERIOD = 21              # Medium EMA for trend confirmation
MOMENTUM_PERIOD = 5                 # Price momentum lookback (bars)
MOMENTUM_THRESHOLD = 0.3            # Price change % to confirm momentum (0.3% = 3 pips on XAUUSD at 2000)

# EMA Cross Detection
EMA_CROSS_FAST = 9                  # Fast EMA for crossover
EMA_CROSS_SLOW = 21                 # Slow EMA for crossover
EMA_SEPARATION_THRESHOLD = 0.15    # Min % separation to confirm trend (0.15% = 3 pips at 2000)

# MILD_TREND Consecutive Loss Protection
MILD_TREND_MAX_CONSECUTIVE_LOSSES = 3   # Pause after 3 consecutive losses
MILD_TREND_PAUSE_MINUTES = 20           # Pause duration in minutes

# DI difference for trend confirmation
REGIME_DI_DIFF_THRESHOLD = 10       # |DI+ - DI-| > 10 confirms trend direction

# Hurst Exponent (Mean Reversion vs Trending)
HURST_WINDOW = 50                   # Reduced lookback for faster calculation (was 100)
HURST_MEAN_REVERSION_MAX = 0.45     # Below = strong mean reversion (good for grid)
HURST_TRENDING_MIN = 0.55           # Above = trending market (dangerous for grid)

# Bollinger Bands (Squeeze Detection)
BB_PERIOD = 20                      # Bollinger Band period
BB_STD_DEV = 2.0                    # Standard deviation multiplier
BB_SQUEEZE_PERCENTILE = 10          # Width below 10th percentile = squeeze (reduced from 20 to avoid false positives)
BB_SQUEEZE_LOOKBACK = 200           # Lookback for percentile calculation (increased from 100 → ~16h on M5)

# Z-Score (Mean Reversion Entry Filter)
ZSCORE_FILTER_ENABLED = False       # DISABLED for pure grid (set True to filter by z-score)
ZSCORE_PERIOD = 20                  # Z-Score calculation period
ZSCORE_ENTRY_MIN = 0.5              # Very relaxed for grid: |Z| > 0.5 to enter (was 1.0)
ZSCORE_EXTREME = 1.5                # Extreme threshold (was 2.0)

# RSI Entry Filter (Overbought/Oversold) - ENABLED for Grid quality
RSI_FILTER_ENABLED = True           # ENABLED to filter bad grid entries
RSI_OVERSOLD = 40                   # BUY when RSI < 40 (meaningful pullback)
RSI_OVERBOUGHT = 60                 # SELL when RSI > 60 (meaningful bounce)
RSI_EXTREME_OVERSOLD = 30           # Very strong BUY signal
RSI_EXTREME_OVERBOUGHT = 70         # Very strong SELL signal

# Stochastic Oscillator
STOCH_K_PERIOD = 14                 # %K period
STOCH_D_PERIOD = 3                  # %D period
STOCH_OVERSOLD = 20                 # Oversold threshold
STOCH_OVERBOUGHT = 80               # Overbought threshold

# Legacy thresholds (kept for backward compatibility)
REGIME_ADX_THRESHOLD = REGIME_ADX_MILD_TREND_MAX  # For old code

# ========================================
# TIMING ANALYSIS (MFE/MAE-based Auto-Fix)
# ========================================
# MFE/MAE diagnosis thresholds
TIMING_ANALYSIS_MIN_TRADES = 20       # Minimum trades with MFE/MAE data to analyze
TIMING_SL_TIGHT_MFE_THRESHOLD = 30.0  # If LOSS trade had MFE > 30 pips -> SL too tight
TIMING_WRONG_DIR_MFE_THRESHOLD = 5.0  # If LOSS trade had MFE < 5 pips -> wrong direction
TIMING_EXIT_EARLY_RATIO = 3.0         # If WIN trade MFE > 3× profit -> exited too early
TIMING_ACTION_THRESHOLD_PCT = 40      # If >40% of trades have same issue -> trigger auto-fix

# Auto-fix adjustment magnitudes
TIMING_SL_BUFFER_INCREMENT = 0.3      # Increase SL_ATR_MULTIPLIER by 0.3 if SL too tight
TIMING_BE_TRIGGER_INCREMENT = 10      # Increase BREAKEVEN_TRIGGER_PIPS by 10 if SL too tight
TIMING_TRAILING_DISTANCE_INCREMENT = 5   # Increase TRAILING_STOP_DISTANCE_PIPS by 5 if exit too early
TIMING_TRAILING_ACTIVATION_INCREMENT = 10  # Increase TRAILING_ACTIVATION_PIPS by 10 if exit too early
TIMING_RSI_TIGHTEN_INCREMENT = 5      # Change RSI thresholds by 5 if wrong direction

# ========================================
# NEWS FILTER SETTINGS
# ========================================
NEWS_FILTER_ENABLED = True

# High-impact USD news events to avoid
HIGH_IMPACT_KEYWORDS = [
    "NFP", "Non-Farm", "FOMC", "Federal Reserve", "Interest Rate",
    "GDP", "CPI", "Inflation", "Unemployment", "Retail Sales"
]

# Time buffer around news events (in minutes)
NEWS_BUFFER_BEFORE_MINUTES = 30  # Stop trading 30 min before
NEWS_BUFFER_AFTER_MINUTES = 15   # Resume trading 15 min after

# News API settings
NEWS_API_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NEWS_FETCH_INTERVAL_HOURS = 6  # Fetch news calendar every 6 hours

# ========================================
# TRADING SESSIONS (Session-Specific Tuning)
# ========================================
# Broker timezone (auto-detected at startup, can override)
BROKER_TIMEZONE = 'UTC'  # Will be auto-detected, fallback to UTC

# Session definitions with specific grid/TP multipliers
# Times are in BROKER timezone (UTC+0)
SESSION_ASIA = {
    'name': 'ASIA',
    'start': time(0, 0),    # 00:00 UTC
    'end': time(8, 0),      # 08:00 UTC
    'grid_step_multiplier': 0.8,   # Grid dày hơn (thường sideways)
    'tp_multiplier': 0.7,          # TP ngắn hơn
    'sl_multiplier': 1.0,          # SL giữ nguyên — was 0.8 which caused lot inflation when SL already clamped
    'max_positions': 2,            # Giảm từ 3 xuống 2 (ASIA low liquidity, rủi ro cao)
    'description': 'Low volatility, sideways, tight grid'
}

SESSION_EUROPE = {
    'name': 'EUROPE',
    'start': time(8, 0),    # 08:00 UTC
    'end': time(13, 0),     # 13:00 UTC (before US overlap)
    'grid_step_multiplier': 1.3,   # Grid rộng hơn (Europe volatility cao hơn Asia)
    'tp_multiplier': 1.2,          # TP xa hơn để bắt trend moves
    'sl_multiplier': 1.2,          # SL rộng hơn (50 × 1.2 = 60 pips) để tránh bị stop out
    'max_positions': 1,            # Giảm xuống 1 vị thế (an toàn hơn)
    'rsi_filter_enabled': True,    # Bật RSI filter
    'zscore_filter_enabled': True, # Bật Z-Score filter
    'rsi_oversold': 40,            # Strict RSI: BUY khi RSI < 40
    'rsi_overbought': 60,          # Strict RSI: SELL khi RSI > 60
    'zscore_threshold': 1.0,       # Z-Score threshold stricter
    'description': 'Medium-high volatility, wider grid, single position for safety'
}

SESSION_OVERLAP = {
    'name': 'EU-US OVERLAP',
    'start': time(13, 0),   # 13:00 UTC (London/NY overlap)
    'end': time(17, 0),     # 17:00 UTC
    'grid_step_multiplier': 1.5,   # Grid RẤT rộng (high volatility)
    'tp_multiplier': 1.3,          # TP xa hơn
    'sl_multiplier': 1.3,          # SL rộng hơn (50 × 1.3 = 65 pips) - high volatility
    'max_positions': 1,            # Chỉ 1 vị thế (rủi ro cao)
    'description': 'Highest volatility, widest grid, single position'
}

SESSION_US = {
    'name': 'US',
    'start': time(17, 0),   # 17:00 UTC (after overlap)
    'end': time(22, 0),     # 22:00 UTC
    'grid_step_multiplier': 1.2,   # Grid rộng
    'tp_multiplier': 1.1,
    'sl_multiplier': 1.1,          # SL hơi rộng (50 × 1.1 = 55 pips)
    'max_positions': 2,
    'description': 'Medium-high volatility'
}

SESSION_NIGHT = {
    'name': 'NIGHT',
    'start': time(22, 0),   # 22:00 UTC
    'end': time(23, 59),    # 23:59 UTC
    # DISABLED - Night session có spread cao, liquidity thấp, dễ có spike bất ngờ
    'grid_step_multiplier': 1.5,   # Grid rất rộng nếu trade
    'tp_multiplier': 0.6,          # TP ngắn - chốt nhanh
    'sl_multiplier': 1.5,          # SL rộng hơn để tránh spike
    'max_positions': 0,            # TẮT TRADING - Phiên này rủi ro cao
    'rsi_filter_enabled': True,
    'zscore_filter_enabled': True,
    'rsi_oversold': 30,            # Rất strict: chỉ BUY khi RSI < 30
    'rsi_overbought': 70,          # Rất strict: chỉ SELL khi RSI > 70
    'zscore_threshold': 1.5,       # Z-Score rất strict
    'trading_disabled': True,      # Flag để skip phiên này hoàn toàn
    'description': 'DISABLED - Low liquidity, high spread, unpredictable spikes'
}

# All sessions in order of priority (first match wins)
SESSIONS_CONFIG = [SESSION_OVERLAP, SESSION_EUROPE, SESSION_US, SESSION_ASIA, SESSION_NIGHT]

# Legacy compatibility
TRADING_SESSIONS = [
    {"name": "Asian", "start": time(0, 0), "end": time(8, 0)},
    {"name": "London", "start": time(8, 0), "end": time(17, 0)},
    {"name": "New York", "start": time(13, 0), "end": time(22, 0)},
    {"name": "Late NY", "start": time(22, 0), "end": time(23, 59)},
]

# High-volatility session (London-NY overlap) - legacy
HIGH_VOLATILITY_SESSION = {"start": time(13, 0), "end": time(17, 0)}
HIGH_VOL_RISK_MULTIPLIER = 0.7
HIGH_VOL_MAX_POSITIONS = 1

# ========================================
# BASKET PROFIT CLOSING
# ========================================
BASKET_PROFIT_ENABLED = True
BASKET_PROFIT_TARGET_PERCENT = 0.5    # Close all positions when 0.5% account profit
BASKET_PROFIT_TARGET_PIPS = 50        # OR when 50 pips total profit
BASKET_MIN_POSITIONS = 2              # Need at least 2 positions to trigger basket close

# ========================================
# MULTI-TIMEFRAME CONFLUENCE
# ========================================
MTF_FILTER_ENABLED = True              # Enabled for grid quality filtering on M5
MTF_TIMEFRAME = 'M30'                 # Use M30 for trend direction (paired with M5 primary)
MTF_EMA_PERIOD = 25                   # EMA 25 on M30 (≈ 750 min = same coverage as EMA50 on M15)
MTF_STRICT_MODE = False               # False: allow counter-trend grid trades
                                      # Grid trading profits from mean reversion, not trend following

# ========================================
# SMART GAP (Z-Score based grid spacing)
# ========================================
SMART_GAP_ENABLED = True
SMART_GAP_ZSCORE_MULTIPLIER = 0.3     # Grid expands by 30% per Z-Score unit
SMART_GAP_MAX_MULTIPLIER = 2.0        # Maximum grid expansion (200%)
SMART_GAP_MIN_ZSCORE = 1.0            # Start expanding when |Z| > 1.0

# ========================================
# TREND FOLLOWING SETTINGS
# ========================================
# Enable trend following when regime is TRENDING or STRONG_TREND
TREND_FOLLOW_ENABLED = True

# Risk/Reward settings (WIDENED - prevent immediate stop-outs in volatile markets)
# CRITICAL FIX: 30 pip SL was too tight for Gold volatility, caused rapid losses
TREND_FOLLOW_SL_PIPS = 80              # Initial SL (scaled for M5, will be overridden by ATR-based)
TREND_FOLLOW_TP_PIPS = 200             # Fixed TP (scaled for M5, only used if PURE_TRAILING disabled)

# ATR-based TF SL (fully adaptive — clamps scale with ATR)
TF_SL_ATR_ENABLED = True               # Enable ATR-based SL for Trend Following
TF_SL_ATR_MULTIPLIER = 1.0             # SL = ATR × 1.0 (gives room for M5 noise)
TF_SL_MIN_ATR_MULT = 0.3              # Floor = ATR × 0.3 (adaptive minimum)
TF_SL_MAX_ATR_MULT = 2.0              # Ceiling = ATR × 2.0 (adaptive maximum)
TF_SL_MIN_PIPS = 40                    # Absolute floor (pips) — safety net for low ATR
TF_SL_MAX_PIPS = 5000                  # Absolute ceiling (pips) — safety net, rarely hit
TREND_FOLLOW_TRAILING_TP = True        # Use trailing instead of fixed TP

# PURE TRAILING SL MODE (NEW) - Let profits run, only trail SL
# Instead of fixed TP, TF positions use ONLY trailing SL to exit
# This maximizes profit capture in strong trends
TF_PURE_TRAILING_ENABLED = True         # Enable pure trailing (no fixed TP)

# ATR-BASED ADAPTIVE TRAILING (Flexible Bot - Phase 1)
# Trailing steps now scale with ATR instead of fixed pip values
TF_TRAILING_ATR_BASED = True            # Enable ATR-driven trailing

# Breakeven (BE): Move SL to BE early to protect capital
TF_BE_ATR_MULT = 0.15                   # BE activation = ATR × 0.15 (16-38 pips)
TF_BE_LOCK_ATR_MULT = 0.06              # BE lock = ATR × 0.06 (7-15 pips)

# Step 1: Initial trailing (moderate)
TF_S1_ACT_ATR_MULT = 0.30               # S1 activation = ATR × 0.30 (33-76 pips)
TF_S1_TRAIL_ATR_MULT = 0.15             # S1 trail distance = ATR × 0.15 (16-38 pips)

# Step 2: Medium profit trailing (tighter)
TF_S2_ACT_ATR_MULT = 0.80               # S2 activation = ATR × 0.80 (87-203 pips)
TF_S2_TRAIL_ATR_MULT = 0.12             # S2 trail distance = ATR × 0.12 (13-30 pips)

# Step 3: High profit trailing (very tight to lock gains)
TF_S3_ACT_ATR_MULT = 1.50               # S3 activation = ATR × 1.50 (164-381 pips)
TF_S3_TRAIL_ATR_MULT = 0.08             # S3 trail distance = ATR × 0.08 (9-20 pips)

# Legacy fixed-pip trailing (used when TF_TRAILING_ATR_BASED=False)
TF_TRAILING_BREAKEVEN_PIPS = 20         # Move SL to BE after +20 pips (scaled M5)
TF_TRAILING_BREAKEVEN_LOCK = 8          # Lock +8 pips at breakeven (scaled M5)
TF_TRAILING_STEP1_ACTIVATION = 40       # Step 1: Start trailing after +40 pips (scaled M5)
TF_TRAILING_STEP1_DISTANCE = 25         # Step 1: Trail 25 pips behind price
TF_TRAILING_STEP2_ACTIVATION = 100      # Step 2: Tighter trailing after +100 pips
TF_TRAILING_STEP2_DISTANCE = 20         # Step 2: Trail 20 pips behind price
TF_TRAILING_STEP3_ACTIVATION = 200      # Step 3: Very tight after +200 pips
TF_TRAILING_STEP3_DISTANCE = 12         # Step 3: Trail 12 pips behind (lock most profit)
TF_TRAILING_UPDATE_EVERY_CANDLE = True  # Update trailing SL every M1 candle

# Position limits
TREND_FOLLOW_MAX_POSITIONS = 2         # Max positions in trend mode

# Pullback entry settings
# RSI thresholds for pullback detection in trend following
# These are LOOSER than before to allow more TF entries
TREND_FOLLOW_PULLBACK_RSI_BUY = 45     # BUY when RSI < 45 in uptrend (meaningful pullback)
TREND_FOLLOW_PULLBACK_RSI_SELL = 55    # SELL when RSI > 55 in downtrend (meaningful bounce)
TREND_FOLLOW_EMA_PERIOD = 20           # Use EMA20 for pullback detection

# Momentum entry (no pullback required when trend is very strong)
TREND_FOLLOW_MOMENTUM_ENTRY = True     # Allow entry without pullback in strong trends
TREND_FOLLOW_MOMENTUM_ADX_MIN = 35     # Minimum ADX for momentum entry (strong trend)

# ========================================
# STRONG SIGNAL OVERRIDE (MTF Conflict Bypass)
# ========================================
# When M1 shows very strong signals, allow TF entry even if MTF (M15) conflicts
# This prevents missing breakouts and strong momentum moves
TF_STRONG_SIGNAL_OVERRIDE = True       # Enable strong signal override

# Override conditions (any ONE of these triggers override):
TF_OVERRIDE_ADX_MIN = 45               # ADX >= 45 = very strong trend on M1
TF_OVERRIDE_DI_DIFF_MIN = 25           # |DI+ - DI-| >= 25 = clear directional dominance
TF_OVERRIDE_RSI_EXTREME_BUY = 25       # RSI <= 25 = extremely oversold (strong BUY signal)
TF_OVERRIDE_RSI_EXTREME_SELL = 75      # RSI >= 75 = extremely overbought (strong SELL signal)
TF_OVERRIDE_CONSECUTIVE_CANDLES = 5    # 5+ consecutive candles same direction = breakout

# Safety: Reduce lot size when overriding MTF conflict
TF_OVERRIDE_LOT_MULTIPLIER = 0.5       # Use 50% lot size when overriding

# Trailing stop for trend following (LEGACY - used only if TF_PURE_TRAILING_ENABLED=False)
TREND_FOLLOW_TRAILING_ACTIVATION = 50  # Activate after +50 pips profit (scaled M5)
TREND_FOLLOW_TRAILING_DISTANCE = 30    # Trail at 30 pips from current price (scaled M5)

# TF Maximum Floating Loss Protection (per position)
TF_MAX_FLOATING_LOSS_PERCENT = 5.0     # Max floating loss per TF position before closing

# TF Entry Filter - Require minimum ADX for entry (DEFAULTS - overridden by AdaptiveParameterEngine)
TF_ADX_MIN_THRESHOLD = 30              # Increased from 25 - require stronger trend (less TF losses)
TF_ADX_DECLINING_SKIP = True           # Skip entry if ADX is declining (trend weakening)

# TF Consecutive Loss Protection (DEFAULTS - overridden by AdaptiveParameterEngine)
TF_MAX_CONSECUTIVE_LOSSES = 2          # Reduced from 3 - pause earlier to protect capital
TF_PAUSE_MINUTES = 45                  # Increased from 30 - longer pause after losses

# TF Session Risk Reduction (DEFAULTS - overridden by AdaptiveParameterEngine)
# These will be calculated dynamically based on session profitability analysis
TF_US_SESSION_LOT_MULTIPLIER = 1.0     # Default US session multiplier
TF_EUROPE_SESSION_LOT_MULTIPLIER = 1.0 # Default Europe session multiplier

# Strong trend behavior (ADX > 40)
STRONG_TREND_TRADE_ENABLED = True      # Trade even in strong trends (carefully)
STRONG_TREND_REDUCED_SIZE = 0.5        # Use 50% of normal lot size in strong trends

# DANGEROUS HOURS FILTER (AUTO-LEARNED from trade history)
# These are INITIAL DEFAULTS only - Learning Engine will detect and override
# based on actual trade performance. The system learns which hours are
# dangerous for YOUR specific broker/market conditions.
DANGEROUS_HOURS_ENABLED = True         # Enable dangerous hour filter
DANGEROUS_HOURS = []                   # Empty = Learning Engine will auto-detect
DANGEROUS_HOURS_BUFFER_MINUTES = 10    # Buffer before/after dangerous hour (reduced from 15)
DANGEROUS_HOURS_MIN_TRADES = 50        # Min trades before Learning Engine activates
MAX_DANGEROUS_HOURS = 4               # Max hours that can be blocked simultaneously
DANGEROUS_HOURS_MAX_BLOCK_DAYS = 7    # Auto-expire blocks after N days

# SPREAD FILTER (prevents entries during wide-spread conditions)
# Adaptive: spread limit scales with ATR so it stays relevant at any gold price
MAX_SPREAD_ATR_MULT = 0.05      # Skip entry if spread > 5% of ATR (adaptive)
MAX_SPREAD_PIPS = 25            # Absolute fallback if ATR not available
MAX_SPREAD_FILTER_ENABLED = True # Enable spread filter for live trading

# LOT SIZE SAFETY CAP (prevents oversized positions regardless of calculation)
# Even if SL calculation is wrong, lot can never exceed this
MAX_LOT_SIZE = 0.50              # Absolute max lot size per trade
MAX_RISK_PER_TRADE_USD = 100.0   # Absolute max dollar risk per trade

# Weekend trading (not recommended for gold)
TRADE_ON_WEEKENDS = False

# ========================================
# ADAPTIVE PARAMETER DEFAULTS
# ========================================
# NOTE: These are DEFAULT values. They will be OVERRIDDEN by AdaptiveParameterEngine
# when sufficient trade history data is available (see learning_engine.py).
# AdaptiveParameterEngine analyzes live_trade_history.csv and calculates optimal
# parameters based on actual performance data.

# Grid Trading Defaults (overridden by AdaptiveParameterEngine)
GRID_ENABLED = True                    # Master switch for Grid trading
GRID_SIDEWAYS_ONLY = True              # Only trade Grid in SIDEWAYS regime
GRID_MILD_TREND_ENABLED = False        # Disable Grid in MILD_TREND (only SIDEWAYS)

# Grid Consecutive Loss Protection (NEW — mirrors TF protection)
GRID_MAX_CONSECUTIVE_LOSSES = 3        # Pause grid after 3 consecutive losses
GRID_PAUSE_MINUTES = 30               # Pause duration in minutes

# Daily Loss Limit (NEW — circuit breaker)
DAILY_LOSS_LIMIT_ENABLED = True        # Enable daily loss limit
DAILY_LOSS_LIMIT_PERCENT = 3.0         # Stop trading if daily loss > 3% of balance
GRID_SELL_DISABLED = False             # Allow SELL Grid orders (adaptive decides)

# Pending Breakout Defaults (overridden by AdaptiveParameterEngine)
PENDING_BREAKOUT_TRADE_ENABLED = True  # Trade in PENDING_BREAKOUT (adaptive decides)
PENDING_BREAKOUT_CLOSE_TF = True       # Close TF positions when entering PENDING_BREAKOUT

# Session Multipliers Defaults (overridden by AdaptiveParameterEngine)
SESSION_MULTIPLIER_ENABLED = True      # Enable session-based lot size adjustments
SESSION_DEFAULT_MULTIPLIER = 1.0       # Default lot multiplier (no adjustment)

# ========================================
# BACKTESTING SETTINGS (REALISTIC)
# ========================================
# Historical data path (auto-generated based on SYMBOL)
HISTORICAL_DATA_PATH = f"data/{SYMBOL}_M1.csv"

# Backtest date range
BACKTEST_START_DATE = "2025-10-20"  # Adjust based on your data
BACKTEST_END_DATE = "2026-01-15"    # Adjust based on your data

# Spread modeling (in pips) - REALISTIC for XAUUSD
BACKTEST_SPREAD_PIPS = 4.0  # Normal spread (increased from 2.5)
BACKTEST_SPREAD_HIGH_VOL_PIPS = 8.0  # High-volatility spread (news, overlap)
BACKTEST_SPREAD_MULTIPLIER_HIGH_VOL = 2.0  # Spread widens 2x during high-vol

# Commission (USD per lot) - REALISTIC
BACKTEST_COMMISSION_PER_LOT = 7.0  # Standard broker commission (~$7/lot round-trip)

# Slippage modeling (in pips) - REALISTIC for M1 Grid
BACKTEST_SLIPPAGE_PIPS = 2.5  # Average slippage (increased from 1.0)
BACKTEST_SLIPPAGE_HIGH_VOL_PIPS = 5.0  # High-volatility slippage

# Order fill rejection rate (0.0 to 1.0)
BACKTEST_FILL_REJECTION_RATE = 0.02  # 2% of orders rejected (realistic)

# Realistic execution delays
BACKTEST_EXECUTION_DELAY_MS = 100  # 100ms average execution delay

# ========================================
# LOGGING SETTINGS
# ========================================
LOG_LEVEL = "INFO"  # Options: DEBUG, INFO, WARNING, ERROR
LOG_FILE = "logs/gold_grid_bot.log"
LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
LOG_BACKUP_COUNT = 5

# ========================================
# PERFORMANCE METRICS
# ========================================
# Expected performance (for monitoring)
EXPECTED_WIN_RATE_MIN = 0.55  # Minimum acceptable win rate
EXPECTED_SHARPE_RATIO_MIN = 1.2  # Minimum acceptable Sharpe ratio
EXPECTED_MAX_DRAWDOWN_MAX = 0.20  # Maximum acceptable drawdown (20%)

# ========================================
# UTILITY CONSTANTS
# ========================================
# XAUUSD specifications
XAUUSD_POINT = 0.01  # 1 pip = 0.01 for XAUUSD
XAUUSD_TRADE_CONTRACT_SIZE = 100  # Contract size for XAUUSD
XAUUSD_VOLUME_MIN = 0.01  # Minimum lot size
XAUUSD_VOLUME_MAX = 100.0  # Maximum lot size
XAUUSD_VOLUME_STEP = 0.01  # Lot size step

# Pip value calculation
def calculate_pip_value(volume=1.0):
    """
    Calculate pip value for XAUUSD
    volume: lot size (1.0 = 1 standard lot)
    Returns: USD value of 1 pip movement
    """
    return volume * XAUUSD_TRADE_CONTRACT_SIZE * XAUUSD_POINT

# ========================================
# VALIDATION
# ========================================
def validate_config():
    """
    Validate configuration parameters
    Raises ValueError if any parameter is invalid
    """
    assert INITIAL_BALANCE > 0, "Initial balance must be positive"
    assert 0 < BASE_RISK_PERCENT <= 10, "Risk percent must be between 0 and 10"
    assert MIN_GRID_STEP_PIPS < MAX_GRID_STEP_PIPS, "Min grid step must be less than max"
    assert BREAKEVEN_TRIGGER_PIPS > BREAKEVEN_LOCK_PIPS, "BE trigger must be greater than BE lock"
    assert TRAILING_STOP_ACTIVATION_PIPS > TRAILING_STOP_DISTANCE_PIPS, "Trailing activation must be greater than distance"
    
    print("[OK] Configuration validated successfully")

if __name__ == "__main__":
    validate_config()
    print(f"Current Mode: {CURRENT_MODE}")
    print(f"Symbol: {SYMBOL}")
    print(f"Base Risk: {BASE_RISK_PERCENT}%")
    print(f"Base Grid Step: {BASE_GRID_STEP_PIPS} pips")
