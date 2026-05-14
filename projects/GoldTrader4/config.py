"""
MS-FQTS Configuration
Macro-Structural Fuzzy Quant System for Gold Futures
"""
import os
from dotenv import load_dotenv

load_dotenv()

# ─── MT5 Connection ──────────────────────────────────────────────────
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")
MT5_PATH = os.getenv("MT5_PATH", "") or None  # None = auto-detect

# ─── Symbol ──────────────────────────────────────────────────────────
SYMBOL = "XAUUSDm"

# ─── FRED API ────────────────────────────────────────────────────────
FRED_API_KEY = os.getenv("FRED_API_KEY", "")

# ─── Risk Parameters ────────────────────────────────────────────────
MAX_RISK_PCT = 0.02          # 2% risk per trade
SL_MULTIPLIER = 1.0          # SL = 1.0 * Ensemble Volatility (giảm từ 1.5 để SL hẹp hơn)
MAGIC_NUMBER = 777888        # Unique ID for this bot's orders
MIN_CONFIDENCE = 0.45        # Optimal threshold from sweep (PF=1.25, WR=66.1%, Ret=+4.44%)
MAX_DRAWDOWN_PCT = 0.10      # Circuit breaker: stop trading if DD > 10% from peak

# ─── Fuzzy Thresholds ───────────────────────────────────────────────
LONG_THRESHOLD = 65          # Z* > 65 -> LONG
SHORT_THRESHOLD = 35         # Z* < 35 -> SHORT
BREAKEVEN_TRIGGER_RATIO = 0.7  # Breakeven khi profit >= 0.7x SL_distance (giảm từ 1.0)

# ─── Timing ──────────────────────────────────────────────────────────
LOOP_INTERVAL_SECONDS = 3600     # 1 hour  — main signal loop
TRAILING_INTERVAL_SECONDS = 300  # 5 minutes — trailing/breakeven micro-loop
POSITION_POLL_SECONDS = 30       # Poll for SL/TP hits during sleep
EXPIRY_WARNING_DAYS = 3          # Days before contract expiry to force close

# ─── Quant Parameters ───────────────────────────────────────────────
VOLATILITY_WINDOW = 20       # Rolling window for volatility calcs
OBV_EMA_PERIOD = 3           # EMA period for OBV trend
SEMI_DEV_WINDOW = 20         # Rolling window for semi-deviation

# ─── Safety ──────────────────────────────────────────────────────────
DRY_RUN = False              # False = LIVE trading (user confirmed)

# ─── Logging ─────────────────────────────────────────────────────────
LOG_FILE = "ms_fqts.log"
LOG_LEVEL = "INFO"
