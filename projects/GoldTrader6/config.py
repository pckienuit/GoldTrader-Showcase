"""
Runtime configuration for GoldTrader6.

Values are read from .env first and then from the process environment. The
loader is intentionally small so the project does not require python-dotenv.
"""

from pathlib import Path
import os


BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"


def _load_dotenv(path: Path = ENV_PATH) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _env_str(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_optional_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


_load_dotenv()

# Runtime mode
MODE = _env_str("MODE", "BACKTEST").upper()
CSV_PATH = _env_str("CSV_PATH", "xauusd_m5.csv")
ACCOUNT_BALANCE = _env_float("ACCOUNT_BALANCE", 10_000.0)

# Indicator/runtime controls
COMPUTE_GARCH = _env_bool("COMPUTE_GARCH", False)
GARCH_WINDOW = _env_int("GARCH_WINDOW", 500)
WARMUP_BARS = _env_int("WARMUP_BARS", 60)

# Strategy controls
CONSENSUS_THRESHOLD = _env_float("CONSENSUS_THRESHOLD", 78.0)
MAX_OPEN_ORDERS = _env_int("MAX_OPEN_ORDERS", 1)
TP_RR = _env_float("TP_RR", 0.8)
ORDER_MAX_AGE_BARS = _env_int("ORDER_MAX_AGE_BARS", 4)
ENTRY_BUFFER = _env_float("ENTRY_BUFFER", 0.12)
SL_MULTIPLIER_SCALE = _env_float("SL_MULTIPLIER_SCALE", 0.95)
MAX_HOLD_BARS = _env_int("MAX_HOLD_BARS", 3)
ALLOWED_REGIMES = tuple(
    item.strip()
    for item in _env_str("ALLOWED_REGIMES", "normal").split(",")
    if item.strip()
)
ADX_MIN = _env_float("ADX_MIN", 18.0)
ADX_MAX = _env_float("ADX_MAX", 35.0)
EMA_FILTER = _env_str("EMA_FILTER", "against_slope")
USE_MIDLINE_TP = _env_bool("USE_MIDLINE_TP", True)
TRAILING_FACTOR = _env_float("TRAILING_FACTOR", 0.0)

# XAU/USD risk model. Many MT5 gold symbols quote 0.01 points, while traders
# often describe one pip as 0.10 price units. Keep this configurable.
PIP_SIZE = _env_float("PIP_SIZE", 0.10)
PIP_VALUE_PER_LOT = _env_float("PIP_VALUE_PER_LOT", 10.0)
SL_MIN_PIPS = _env_float("SL_MIN_PIPS", 40.0)
SL_MAX_PIPS = _env_float("SL_MAX_PIPS", 500.0)
LOT_MIN = _env_float("LOT_MIN", 0.01)
LOT_MAX = _env_float("LOT_MAX", 0.50)

# Spec risk percentages: 0.5%, 0.4%, 0.3%.
RISK_CALM_PCT = _env_float("RISK_CALM_PCT", 0.5)
RISK_NORMAL_PCT = _env_float("RISK_NORMAL_PCT", 0.4)
RISK_SHOCK_PCT = _env_float("RISK_SHOCK_PCT", 0.3)

# ATR-ratio fallback when arch/GARCH is disabled.
ANFIS_PROXY_SHOCK_RATIO = _env_float("ANFIS_PROXY_SHOCK_RATIO", 1.40)
ANFIS_PROXY_CALM_RATIO = _env_float("ANFIS_PROXY_CALM_RATIO", 0.80)
ANFIS_PROXY_BSWAN_RATIO = _env_float("ANFIS_PROXY_BSWAN_RATIO", 1.80)

# MT5 paper/demo account settings.
MT5_LOGIN = _env_optional_int("MT5_LOGIN")
MT5_PASSWORD = _env_str("MT5_PASSWORD", "")
MT5_SERVER = _env_str("MT5_SERVER", "")
MT5_TERMINAL_PATH = _env_str("MT5_TERMINAL_PATH", "")
MT5_SYMBOL = _env_str("MT5_SYMBOL", "XAUUSDm")
MT5_TIMEFRAME = _env_str("MT5_TIMEFRAME", "M5")
MT5_BARS = _env_int("MT5_BARS", 1000)
MT5_MAGIC = _env_int("MT5_MAGIC", 660006)
MT5_DEVIATION = _env_int("MT5_DEVIATION", 20)
MT5_DRY_RUN = _env_bool("MT5_DRY_RUN", False)
PAPER_TRADE_ONLY = _env_bool("PAPER_TRADE_ONLY", True)
ALLOW_REAL_TRADING = _env_bool("ALLOW_REAL_TRADING", False)

# Logging
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "goldtrader6.log"
TRADE_CSV = LOG_DIR / "trade_history.csv"
STATE_FILE = LOG_DIR / "state.json"

# =============================================================================
# NEW FEATURES (Phase 1-4) - Default OFF for backward compatibility
# =============================================================================

# --- ATR-Based Trailing Stop (Phase 2) ---
TF_TRAILING_ATR_BASED = _env_bool("TF_TRAILING_ATR_BASED", False)
TF_BE_ATR_MULT = _env_float("TF_BE_ATR_MULT", 0.5)
TF_BE_LOCK_ATR_MULT = _env_float("TF_BE_LOCK_ATR_MULT", 0.1)
TF_S1_ACT_ATR_MULT = _env_float("TF_S1_ACT_ATR_MULT", 1.0)
TF_S1_TRAIL_ATR_MULT = _env_float("TF_S1_TRAIL_ATR_MULT", 0.5)
TF_S2_ACT_ATR_MULT = _env_float("TF_S2_ACT_ATR_MULT", 2.0)
TF_S2_TRAIL_ATR_MULT = _env_float("TF_S2_TRAIL_ATR_MULT", 0.4)

# --- Trailing Lot (Phase 2) ---
TRAILING_LOT_ENABLED = _env_bool("TRAILING_LOT_ENABLED", False)
WIN_STREAK_FOR_TRAIL = _env_int("WIN_STREAK_FOR_TRAIL", 3)
TRAILING_LOT_MULTIPLIER = _env_float("TRAILING_LOT_MULTIPLIER", 1.5)

# --- Near-Fill Mechanism (Phase 3) ---
NEAR_FILL_ENABLED = _env_bool("NEAR_FILL_ENABLED", False)
NEAR_FILL_ATR_MULT = _env_float("NEAR_FILL_ATR_MULT", 0.3)
NEAR_FILL_MAX_AGE_CANDLES = _env_int("NEAR_FILL_MAX_AGE_CANDLES", 2)

# --- Profit Lock (Phase 3) ---
PROFIT_LOCK_ENABLED = _env_bool("PROFIT_LOCK_ENABLED", False)
PROFIT_LOCK_MULTIPLIER = _env_float("PROFIT_LOCK_MULTIPLIER", 1.2)
PROFIT_LOCK_STOP_PERCENT = _env_float("PROFIT_LOCK_STOP_PERCENT", 10.0)
PROFIT_LOCK_RISK_PERCENT = _env_float("PROFIT_LOCK_RISK_PERCENT", 0.3)

# --- State Persistence (Phase 1) ---
STATE_PERSISTENCE_ENABLED = _env_bool("STATE_PERSISTENCE_ENABLED", False)
STATE_SAVE_ON_ACTION = _env_bool("STATE_SAVE_ON_ACTION", True)

# --- Session Tuning (Phase 4) ---
SESSION_TUNING_ENABLED = _env_bool("SESSION_TUNING_ENABLED", False)
TIMEZONE_OFFSET = _env_int("TIMEZONE_OFFSET", 7)  # UTC+7 for Vietnam
