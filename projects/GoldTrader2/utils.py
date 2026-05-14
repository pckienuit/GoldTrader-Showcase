"""
Adaptive M1 Gold Grid Bot - Utility Functions
Helper functions for logging, time conversions, and validation
"""

import logging
import os
from datetime import datetime, timezone
import pytz
import config

# ========================================
# LOGGING SETUP
# ========================================
def setup_logging():
    """
    Configure logging for the bot
    Creates log directory if it doesn't exist
    Returns configured logger
    """
    # Create logs directory if it doesn't exist
    log_dir = os.path.dirname(config.LOG_FILE)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir)
    
    # Create logger
    logger = logging.getLogger("GoldGridBot")
    logger.setLevel(getattr(logging, config.LOG_LEVEL))
    
    # Clear existing handlers
    logger.handlers = []
    
    # File handler with rotation
    from logging.handlers import RotatingFileHandler
    file_handler = RotatingFileHandler(
        config.LOG_FILE,
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT
    )
    file_handler.setLevel(getattr(logging, config.LOG_LEVEL))
    
    # Console handler with UTF-8 encoding support for Windows
    import sys
    if sys.platform == 'win32':
        # On Windows, wrap stdout to handle Unicode properly
        # Only wrap if not already wrapped (check for 'buffer' attribute)
        import codecs
        if hasattr(sys.stdout, 'buffer'):
            sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, errors='replace')
        if hasattr(sys.stderr, 'buffer'):
            sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, errors='replace')
    
    console_handler = logging.StreamHandler()
    console_handler.setLevel(getattr(logging, config.LOG_LEVEL))
    
    # Formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)
    
    # Warning/Error file handler - separate log for warnings and errors only
    warning_error_log = os.path.join(log_dir if log_dir else 'logs', 'warnings_errors.log')
    warning_error_handler = RotatingFileHandler(
        warning_error_log,
        maxBytes=config.LOG_MAX_BYTES,
        backupCount=config.LOG_BACKUP_COUNT
    )
    warning_error_handler.setLevel(logging.WARNING)  # Only WARNING, ERROR, and CRITICAL
    warning_error_handler.setFormatter(formatter)
    
    # Add handlers
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.addHandler(warning_error_handler)
    
    return logger

# ========================================
# TIME ZONE CONVERSIONS (Auto-Detection)
# ========================================

# Cached broker timezone (set once at startup)
_broker_timezone_cache = None
_broker_utc_offset_hours = None

def detect_broker_timezone():
    """
    Auto-detect broker timezone from MT5 server
    Falls back to UTC if detection fails
    
    Returns: (timezone_name: str, utc_offset_hours: int)
    """
    global _broker_timezone_cache, _broker_utc_offset_hours
    
    if _broker_timezone_cache is not None:
        return _broker_timezone_cache, _broker_utc_offset_hours
    
    try:
        import MetaTrader5 as mt5
        
        if not mt5.initialize():
            raise RuntimeError("MT5 not initialized")
        
        # Get server time
        server_info = mt5.symbol_info_tick(config.SYMBOL)
        if server_info is None:
            raise RuntimeError("Cannot get symbol info")
        
        server_time = datetime.fromtimestamp(server_info.time, tz=timezone.utc)
        local_time = datetime.now(timezone.utc)
        
        # Calculate offset
        diff_seconds = server_time.timestamp() - local_time.timestamp()
        diff_hours = round(diff_seconds / 3600)
        
        # Validate offset range (valid: -12 to +14)
        if not (-12 <= diff_hours <= 14):
            logger = logging.getLogger("GoldGridBot")
            logger.warning(f"Invalid timezone offset detected: UTC{diff_hours:+d} (raw diff: {diff_seconds:.0f}s). Likely stale tick data. Falling back to UTC.")
            diff_hours = 0
        
        # Map offset to timezone
        if diff_hours == 0:
            tz_name = 'UTC'
        elif diff_hours == 2:
            tz_name = 'Europe/Athens'  # EET (GMT+2)
        elif diff_hours == 3:
            tz_name = 'Europe/Moscow'  # MSK (GMT+3)
        else:
            tz_name = f'Etc/GMT{-diff_hours:+d}'
        
        # Validate timezone exists in pytz
        try:
            pytz.timezone(tz_name)
        except pytz.exceptions.UnknownTimeZoneError:
            logger = logging.getLogger("GoldGridBot")
            logger.warning(f"Invalid timezone '{tz_name}', falling back to UTC")
            tz_name = 'UTC'
            diff_hours = 0
        
        _broker_timezone_cache = tz_name
        _broker_utc_offset_hours = diff_hours
        
        logger = logging.getLogger("GoldGridBot")
        logger.info(f"Broker timezone auto-detected: {tz_name} (UTC{diff_hours:+d})")
        
        return tz_name, diff_hours
        
    except Exception as e:
        # Fallback to config value
        _broker_timezone_cache = config.BROKER_TIMEZONE
        _broker_utc_offset_hours = 0
        
        logger = logging.getLogger("GoldGridBot")
        logger.warning(f"Timezone auto-detection failed: {e}. Using {_broker_timezone_cache}")
        
        return _broker_timezone_cache, 0

def get_broker_timezone():
    """
    Get broker timezone (auto-detected or from config)
    """
    tz_name, _ = detect_broker_timezone()
    try:
        return pytz.timezone(tz_name)
    except pytz.exceptions.UnknownTimeZoneError:
        logger = logging.getLogger("GoldGridBot")
        logger.warning(f"Unknown timezone '{tz_name}', using UTC")
        return pytz.UTC

def convert_to_broker_time(dt):
    """
    Convert datetime to broker timezone
    dt: datetime object (can be naive or aware)
    Returns: datetime in broker timezone
    """
    if dt.tzinfo is None:
        # Assume UTC if naive
        dt = pytz.utc.localize(dt)
    
    broker_tz = get_broker_timezone()
    return dt.astimezone(broker_tz)

def get_current_session():
    """
    Get current trading session with its specific parameters
    
    Returns: dict with session name and multipliers
        {
            'name': 'ASIA',
            'grid_step_multiplier': 0.8,
            'tp_multiplier': 0.7,
            'max_positions': 3,
            ...
        }
    """
    broker_time = convert_to_broker_time(datetime.now(timezone.utc))
    current_time = broker_time.time()
    
    # Check sessions in priority order (OVERLAP first as it's subset of others)
    for session in config.SESSIONS_CONFIG:
        start = session['start']
        end = session['end']
        
        # Handle sessions that don't cross midnight
        if start <= current_time < end:
            return session
    
    # Default to ASIA if no match (shouldn't happen with proper config)
    return config.SESSION_ASIA

def get_session_adjusted_params(base_grid_step, base_tp, ml_max_positions=None, base_sl=None):
    """
    Adjust grid parameters based on current trading session
    
    base_grid_step: ML-calculated base grid step
    base_tp: ML-calculated base TP
    ml_max_positions: ML-suggested max positions (can be overridden)
    base_sl: Base stop loss in pips (default: config.BASE_SL_PIPS)
    
    Returns: (adjusted_grid_step, adjusted_tp, adjusted_sl, max_positions, session_name)
    """
    session = get_current_session()
    
    # Use default base_sl if not provided
    if base_sl is None:
        base_sl = config.BASE_SL_PIPS
    
    adjusted_grid = base_grid_step * session['grid_step_multiplier']
    adjusted_tp = base_tp * session['tp_multiplier']
    adjusted_sl = base_sl * session.get('sl_multiplier', 1.0)  # Dynamic SL based on session
    
    # Use session max_positions if more restrictive than ML
    session_max = session['max_positions']
    if ml_max_positions is not None:
        max_positions = min(session_max, ml_max_positions)
    else:
        max_positions = session_max
    
    return adjusted_grid, adjusted_tp, adjusted_sl, max_positions, session['name']

def is_market_open(dt=None):
    """
    Check if forex market is open
    dt: datetime to check (default: now)
    Returns: True if market is open
    """
    if dt is None:
        dt = datetime.now(timezone.utc)
    
    # Convert to broker time
    broker_time = convert_to_broker_time(dt)
    
    # Market is closed on weekends
    if broker_time.weekday() >= 5:  # Saturday or Sunday
        return False
    
    # Friday close (around 22:00 broker time)
    if broker_time.weekday() == 4 and broker_time.hour >= 22:
        return False
    
    # Sunday open (around 22:00 broker time)
    if broker_time.weekday() == 6 and broker_time.hour < 22:
        return False
    
    return True

def is_trading_session(dt=None):
    """
    Check if current time is within configured trading sessions
    dt: datetime to check (default: now)
    Returns: True if within trading session
    """
    if dt is None:
        dt = datetime.now(timezone.utc)
    
    broker_time = convert_to_broker_time(dt)
    current_time = broker_time.time()
    
    for session in config.TRADING_SESSIONS:
        if session['start'] <= current_time <= session['end']:
            return True
    
    return False

def is_high_volatility_session(dt=None):
    """
    Check if current time is within high-volatility session (London-NY overlap)
    This is typically 13:00-17:00 broker time when both markets are active
    dt: datetime to check (default: now)
    Returns: True if within high-volatility session
    """
    if dt is None:
        dt = datetime.now(timezone.utc)
    
    broker_time = convert_to_broker_time(dt)
    current_time = broker_time.time()
    
    high_vol_session = config.HIGH_VOLATILITY_SESSION
    return high_vol_session['start'] <= current_time <= high_vol_session['end']

# ========================================
# PIP CALCULATIONS FOR XAUUSD
# ========================================
def pips_to_price(pips):
    """
    Convert pips to price for XAUUSD
    pips: number of pips
    Returns: price difference
    """
    return pips * config.XAUUSD_POINT

def price_to_pips(price_diff):
    """
    Convert price difference to pips for XAUUSD
    price_diff: price difference
    Returns: number of pips
    """
    return price_diff / config.XAUUSD_POINT

def calculate_pip_value_usd(volume, account_currency='USD'):
    """
    Calculate the USD value of 1 pip movement
    volume: lot size
    account_currency: account currency (default USD)
    Returns: USD value of 1 pip
    """
    # For XAUUSD, 1 pip = 0.01
    # Contract size = 100 oz
    # 1 pip value = volume * contract_size * pip_size
    pip_value = volume * config.XAUUSD_TRADE_CONTRACT_SIZE * config.XAUUSD_POINT
    return pip_value

def calculate_required_margin(volume, price, leverage=100):
    """
    Calculate required margin for a position
    volume: lot size
    price: current XAUUSD price
    leverage: account leverage
    Returns: required margin in USD
    """
    position_size_usd = volume * config.XAUUSD_TRADE_CONTRACT_SIZE * price
    required_margin = position_size_usd / leverage
    return required_margin

# ========================================
# LOT SIZE VALIDATION
# ========================================
def normalize_lot_size(volume):
    """
    Normalize lot size to valid MT5 volume
    volume: desired lot size
    Returns: normalized lot size within min/max/step constraints
    """
    # Round to volume step
    volume = round(volume / config.XAUUSD_VOLUME_STEP) * config.XAUUSD_VOLUME_STEP
    
    # Clamp to min/max
    volume = max(config.XAUUSD_VOLUME_MIN, volume)
    volume = min(config.XAUUSD_VOLUME_MAX, volume)
    
    # Round to 2 decimal places
    volume = round(volume, 2)
    
    return volume

# ========================================
# DATA VALIDATION
# ========================================
def validate_dataframe(df, required_columns):
    """
    Validate that dataframe has required columns
    df: pandas DataFrame
    required_columns: list of required column names
    Raises ValueError if validation fails
    """
    missing_columns = set(required_columns) - set(df.columns)
    if missing_columns:
        raise ValueError(f"DataFrame missing required columns: {missing_columns}")
    
    if len(df) == 0:
        raise ValueError("DataFrame is empty")
    
    return True

def validate_price(price, symbol=config.SYMBOL):
    """
    Validate that price is reasonable for the symbol
    price: price to validate
    symbol: trading symbol
    Returns: True if valid, raises ValueError if not
    """
    if symbol == "XAUUSD":
        # Gold typically trades between 1000 and 3000
        if not 1000 <= price <= 5000:
            raise ValueError(f"Invalid XAUUSD price: {price}")
    
    return True

# ========================================
# FORMAT HELPERS
# ========================================
def format_currency(amount, currency='USD'):
    """
    Format currency amount for display
    amount: numeric amount
    currency: currency symbol
    Returns: formatted string
    """
    return f"{currency} {amount:,.2f}"

def format_percentage(value):
    """
    Format percentage for display
    value: decimal value (0.15 = 15%)
    Returns: formatted string
    """
    return f"{value * 100:.2f}%"

def format_pips(pips):
    """
    Format pips for display
    pips: number of pips
    Returns: formatted string
    """
    return f"{pips:.1f} pips"

# ========================================
# PERFORMANCE METRICS HELPERS
# ========================================
def calculate_profit_pips(entry_price, exit_price, order_type):
    """
    Calculate profit in pips
    entry_price: entry price
    exit_price: exit price
    order_type: 'BUY' or 'SELL'
    Returns: profit in pips (positive or negative)
    """
    if order_type.upper() == 'BUY':
        profit_price = exit_price - entry_price
    elif order_type.upper() == 'SELL':
        profit_price = entry_price - exit_price
    else:
        raise ValueError(f"Invalid order type: {order_type}")
    
    profit_pips = price_to_pips(profit_price)
    return profit_pips

def calculate_profit_usd(entry_price, exit_price, volume, order_type):
    """
    Calculate profit in USD
    entry_price: entry price
    exit_price: exit price
    volume: lot size
    order_type: 'BUY' or 'SELL'
    Returns: profit in USD
    """
    profit_pips = calculate_profit_pips(entry_price, exit_price, order_type)
    pip_value = calculate_pip_value_usd(volume)
    profit_usd = profit_pips * pip_value
    return profit_usd

# ========================================
# FILE MANAGEMENT
# ========================================
def ensure_directory_exists(filepath):
    """
    Ensure directory exists for a given filepath
    filepath: path to file
    Creates directory if it doesn't exist
    """
    directory = os.path.dirname(filepath)
    if directory and not os.path.exists(directory):
        os.makedirs(directory)
        print(f"Created directory: {directory}")

def get_project_root():
    """
    Get project root directory
    Returns: absolute path to project root
    """
    return os.path.dirname(os.path.abspath(__file__))

# ========================================
# MAIN - Test utilities
# ========================================
if __name__ == "__main__":
    # Test logging
    logger = setup_logging()
    logger.info("Testing logger setup")
    
    # Test time conversions
    now = datetime.now(timezone.utc)
    print(f"UTC Time: {now}")
    print(f"Broker Time: {convert_to_broker_time(now)}")
    print(f"Market Open: {is_market_open()}")
    print(f"Trading Session: {is_trading_session()}")
    
    # Test pip calculations
    print(f"\nPip Calculations:")
    print(f"50 pips to price: {pips_to_price(50)}")
    print(f"1.0 price to pips: {price_to_pips(1.0)}")
    print(f"1 pip value (0.01 lot): {format_currency(calculate_pip_value_usd(0.01))}")
    
    # Test lot size normalization
    print(f"\nLot Size Normalization:")
    print(f"0.023 -> {normalize_lot_size(0.023)}")
    print(f"150.0 -> {normalize_lot_size(150.0)}")
    
    # Test profit calculation
    print(f"\nProfit Calculation:")
    profit_pips = calculate_profit_pips(2000.0, 2005.0, 'BUY')
    profit_usd = calculate_profit_usd(2000.0, 2005.0, 0.1, 'BUY')
    print(f"BUY at 2000, exit at 2005: {format_pips(profit_pips)}, {format_currency(profit_usd)}")
