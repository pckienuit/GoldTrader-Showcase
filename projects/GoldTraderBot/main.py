# =============================================================================
# ADVANCED MULTI-SYMBOL TRADING BOT
# Hỗ trợ: Multi-Symbol, Dynamic ADX, Compounding, Session Filtering
# =============================================================================

import MetaTrader5 as mt5
import pandas as pd
import pandas_ta as ta
import time
import json
import logging
from datetime import datetime, timedelta
from trade_logger import get_trade_logger
from mt5_connection import connect_mt5, disconnect_mt5
from candlestick_patterns import detect_bearish_engulfing, detect_bullish_engulfing

from config import (
    SYMBOL, TIMEFRAME, MAGIC_NUMBER,
    EMA_PERIOD, RSI_PERIOD, RSI_MIN, RSI_MAX,
    ADX_PERIOD, ADX_THRESHOLD,
    RISK_NORMAL, RISK_REDUCED, USE_DYNAMIC_RISK,
    RR_RATIO, DEVIATION, CHECK_INTERVAL_SECONDS, M1_CHECK_INTERVAL_SECONDS,
    # Advanced features
    USE_COMPOUNDING, RISK_PERCENT, INITIAL_BALANCE,
    USE_DELEVERAGE, DELEVERAGE_THRESHOLDS,
    USE_MULTI_SYMBOL, SYMBOLS_TO_TRADE,
    USE_SESSION_FILTER, PEAK_HOURS_START, PEAK_HOURS_END,
    PEAK_RISK_MULTIPLIER, OFF_PEAK_RISK_MULTIPLIER, SKIP_OFF_PEAK,
    # Trailing Stop
    USE_TRAILING_STOP, TRAILING_ACTIVATION_PIPS, TRAILING_DISTANCE_PIPS, TRAILING_STEP_PIPS,
    # Dynamic ADX
    USE_MTF_ADX, MTF_TIMEFRAMES, MTF_MIN_CONFIRMS,
    USE_ADAPTIVE_ADX, ADAPTIVE_ADX_LOOKBACK, ADAPTIVE_ADX_BASE, ADAPTIVE_ADX_VOLATILITY_MULT,
    USE_OPTIMIZED_ADX, OPTIMAL_ADX_FILE,
    # Dual-Bot M1 Scalping
    USE_DUAL_BOT, SIDEWAY_ADX_THRESHOLD, SIDEWAY_MIN_CANDLES, M1_RISK_MULTIPLIER,
    USE_ADAPTIVE_ADX_THRESHOLD, ADX_EMA_PERIOD, USE_ADX_SLOPE, ADX_SLOPE_PERIOD,
    ASIAN_SESSION_START, ASIAN_SESSION_END, USE_ASIAN_SESSION_FILTER,
    BLACKOUT_START, BLACKOUT_END, USE_BLACKOUT_FILTER,
    GRID_SPACING_PIPS, GRID_LEVELS, GRID_LOT_MULTIPLIER, GRID_TP_PIPS, GRID_MAX_ORDERS, GRID_SL_PIPS,
    GRID_LEVELS_MIN, GRID_LEVELS_MAX,
    USE_SPREAD_CHECK, GRID_MAX_SPREAD_PIPS, USE_EQUITY_STOP, EQUITY_STOP_PERCENT,
    GRID_MAX_DISTANCE_PIPS, GRID_MAX_DISTANCE_MIN, GRID_MAX_DISTANCE_MAX, GRID_DISTANCE_ATR_MULTIPLIER,
    # Dynamic Grid Adjustment
    USE_DYNAMIC_GRID_ADJUSTMENT, GRID_REPOSITION_THRESHOLD_PIPS,
    GRID_CANDLE_BODY_OFFSET_PIPS, GRID_MIN_CANDLE_BODY_PIPS, GRID_LOOKBACK_CANDLES
)

# -----------------------------------------------------------------------------
# AUTO TIMEZONE ADJUSTMENT
# -----------------------------------------------------------------------------
from timezone_helper import apply_timezone_adjustment_to_config

# Tự động điều chỉnh session hours theo timezone hiện tại
_tz_adjusted = apply_timezone_adjustment_to_config()

if _tz_adjusted['adjustment_needed']:
    # Override config variables
    PEAK_HOURS_START = _tz_adjusted['peak_hours_start']
    PEAK_HOURS_END = _tz_adjusted['peak_hours_end']
    ASIAN_SESSION_START = _tz_adjusted['asian_session_start']
    ASIAN_SESSION_END = _tz_adjusted['asian_session_end']
    BLACKOUT_START = _tz_adjusted['blackout_start']
    BLACKOUT_END = _tz_adjusted['blackout_end']
    
    print(f"[TIMEZONE] Auto-adjusted for UTC{_tz_adjusted['timezone_info']['utc_offset_hours']:+d}")
    print(f"  PEAK_HOURS: {PEAK_HOURS_START}:00-{PEAK_HOURS_END}:00")
    print(f"  ASIAN_SESSION: {ASIAN_SESSION_START}:00-{ASIAN_SESSION_END}:00")
    print(f"  BLACKOUT: {BLACKOUT_START}:00-{BLACKOUT_END}:00")
else:
    print(f"[TIMEZONE] Using default config (UTC+7)")

# -----------------------------------------------------------------------------
# Cấu hình Logging với màu sắc
# -----------------------------------------------------------------------------
import sys

class ColoredFormatter(logging.Formatter):
    """Custom formatter with colors for console output"""
    
    # ANSI color codes
    COLORS = {
        'DEBUG': '\033[36m',      # Cyan
        'INFO': '\033[32m',       # Green
        'WARNING': '\033[33m',    # Yellow
        'ERROR': '\033[31m',      # Red
        'CRITICAL': '\033[35m',   # Magenta
    }
    RESET = '\033[0m'
    BOLD = '\033[1m'
    
    def format(self, record):
        # Lưu levelname gốc
        levelname = record.levelname
        
        # Lấy màu cho level này
        color = self.COLORS.get(levelname, '')
        
        # Apply màu cho toàn bộ log line (levelname + message)
        if color:
            # Format message trước
            result = super().format(record)
            # Wrap toàn bộ trong màu
            result = f"{color}{result}{self.RESET}"
        else:
            result = super().format(record)
        
        # Reset levelname để không ảnh hưởng file handler
        record.levelname = levelname
        
        return result


# Tạo tên file log với timestamp (mỗi lần chạy file mới)
log_filename = f"trading_bot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

# File Handler - chỉ ghi INFO trở lên
file_handler = logging.FileHandler(log_filename, encoding='utf-8')
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

# Console Handler - hiển thị đầy đủ DEBUG với màu sắc
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.DEBUG)
console_handler.setFormatter(ColoredFormatter('%(asctime)s - %(levelname)s - %(message)s'))

# Configure logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)  # Logger level = DEBUG để capture tất cả
logger.addHandler(file_handler)
logger.addHandler(console_handler)

# Tắt propagation để tránh duplicate logs
logger.propagate = False

logger.info(f"Log session started - File: {log_filename}")

# -----------------------------------------------------------------------------
# Biến toàn cục
# -----------------------------------------------------------------------------
last_trade_results = {}  # {symbol: 'WIN'/'LOSS'/None}
current_balance = INITIAL_BALANCE  # Track balance cho compounding

# PERFORMANCE OPTIMIZATION: Cache M5 data to reduce API calls
# Format: {symbol: {'df': DataFrame, 'last_update': datetime, 'last_bar_time': datetime}}
m5_data_cache = {}
M5_CACHE_TTL = 290  # Cache valid for 290 seconds (< 5 minutes)

# Timeframe mapping
TF_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}


# =============================================================================
# PERFORMANCE OPTIMIZATION - M5 DATA CACHE
# =============================================================================

def get_cached_m5_data(symbol, bars_needed=250):
    """
    Lấy M5 data từ cache hoặc fetch mới nếu cần.
    Cache được invalidate khi:
    1. Có M5 bar mới (thời gian thay đổi)
    2. TTL hết hạn (290s)
    
    Performance: Giảm API calls từ 360/giờ → 12/giờ (mỗi M5 bar)
    """
    global m5_data_cache
    
    now = datetime.now()
    cache_entry = m5_data_cache.get(symbol)
    
    # Check cache validity
    needs_refresh = True
    if cache_entry:
        time_since_update = (now - cache_entry['last_update']).total_seconds()
        
        # Fetch fresh để check bar mới
        test_rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 0, 1)
        if test_rates is not None and len(test_rates) > 0:
            latest_bar_time = pd.to_datetime(test_rates[0]['time'], unit='s')
            
            # Cache còn valid nếu: cùng bar VÀ chưa quá TTL
            if latest_bar_time == cache_entry['last_bar_time'] and time_since_update < M5_CACHE_TTL:
                needs_refresh = False
                logger.debug(f"[{symbol}]  Using cached M5 data (age: {time_since_update:.0f}s)")
    
    if needs_refresh:
        # Fetch fresh data
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M5, 0, bars_needed)
        
        if rates is None or len(rates) < ADX_PERIOD + 10:
            return None
        
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        
        # Tính indicators MỘT LẦN
        df['ema_200'] = ta.ema(df['close'], length=EMA_PERIOD)
        df['rsi'] = ta.rsi(df['close'], length=RSI_PERIOD)
        
        adx_data = ta.adx(df['high'], df['low'], df['close'], length=ADX_PERIOD)
        if adx_data is not None:
            df['adx'] = adx_data[f'ADX_{ADX_PERIOD}']
        else:
            df['adx'] = 25
        
        # Tính ADX EMA và Slope cho Dual-Bot (tránh recalculate)
        if USE_ADAPTIVE_ADX_THRESHOLD:
            df['adx_ema'] = df['adx'].ewm(span=ADX_EMA_PERIOD, adjust=False).mean()
        
        if USE_ADX_SLOPE:
            df['adx_slope'] = df['adx'].diff(periods=ADX_SLOPE_PERIOD)
        
        # Update cache
        m5_data_cache[symbol] = {
            'df': df,
            'last_update': now,
            'last_bar_time': df['time'].iloc[-1]
        }
        
        logger.debug(f"[{symbol}]  Refreshed M5 cache ({len(df)} bars)")
    
    return m5_data_cache[symbol]['df'].copy()


def get_account_balance():
    """
    Lấy số dư tài khoản hiện tại từ MT5
    
    LƯU Ý QUAN TRỌNG:
    - Sử dụng BALANCE (không phải equity) để tính lot size
    - Balance = Số dư ban đầu + P/L đã đóng (không bao gồm floating P/L)
    - Nếu bạn có nhiều tài khoản trong MT5, chỉ tài khoản đang login mới được đọc
    """
    account_info = mt5.account_info()
    if account_info:
        # Log chi tiết để debug vấn đề balance
        logger.debug(f"💰 Account #{account_info.login}: Balance=${account_info.balance:.2f}, Equity=${account_info.equity:.2f}, Margin=${account_info.margin:.2f}")
        
        # Trả về BALANCE của tài khoản đang kết nối
        # Đây là số dư thực sự của 1 tài khoản, KHÔNG phải tổng nhiều tài khoản
        return account_info.balance
    
    logger.warning("⚠️ Cannot get account info, using cached balance")
    return current_balance


# =============================================================================
# LOAD OPTIMAL ADX
# =============================================================================

def load_optimal_adx(symbol, session='all'):
    """Load ADX threshold tối ưu từ file optimizer"""
    try:
        with open(OPTIMAL_ADX_FILE, 'r') as f:
            data = json.load(f)
        
        if symbol in data.get('symbols', {}):
            session_key = 'all_sessions' if session == 'all' else session
            return data['symbols'][symbol].get(session_key, {}).get('adx_threshold')
    except:
        pass
    return None


# =============================================================================
# SESSION FILTERING
# =============================================================================

def is_peak_session():
    """
    Kiểm tra có phải giờ cao điểm không (theo giờ hệ thống local)
    
    LƯU Ý QUAN TRỌNG:
    - Code dùng datetime.now() = giờ LOCAL của máy chạy bot
    - Nếu máy ở Việt Nam (UTC+7): Không cần điều chỉnh
    - Nếu máy ở server khác timezone: Cần điều chỉnh PEAK_HOURS trong config
    - Config mặc định: PEAK = 14:00-23:00 (giờ VN = London+NY session)
    """
    now = datetime.now()
    current_hour = now.hour
    
    if PEAK_HOURS_START <= PEAK_HOURS_END:
        return PEAK_HOURS_START <= current_hour < PEAK_HOURS_END
    else:
        return current_hour >= PEAK_HOURS_START or current_hour < PEAK_HOURS_END


def should_skip_trading():
    """Kiểm tra có nên skip trading không (OFF-PEAK mode)"""
    if USE_SESSION_FILTER and SKIP_OFF_PEAK and not is_peak_session():
        return True
    return False


def get_session_multiplier():
    """Lấy hệ số nhân risk theo session"""
    if not USE_SESSION_FILTER:
        return 1.0
    
    if is_peak_session():
        return PEAK_RISK_MULTIPLIER
    return OFF_PEAK_RISK_MULTIPLIER


# =============================================================================
# DUAL-BOT M1 SYSTEM - HELPER FUNCTIONS
# =============================================================================

def is_blackout_period():
    """
    Kiểm tra có phải giờ Blackout không (04:00-06:00 VN)
    Thời điểm ngân hàng đổi phiên, Spread giãn rộng → NGHỈ hoàn toàn
    """
    if not USE_BLACKOUT_FILTER:
        return False  # Không skip nếu tắt filter
    
    now = datetime.now()
    current_hour = now.hour
    
    is_blackout = BLACKOUT_START <= current_hour < BLACKOUT_END
    
    if is_blackout:
        logger.debug(f"Blackout Check: Current={current_hour}:00, Range={BLACKOUT_START}:00-{BLACKOUT_END}:00")
    
    return is_blackout


def is_asian_session():
    """
    Kiểm tra có phải phiên M1 Scalping không (06:00-14:00 VN)
    Đây là vùng "ngủ đông" của EURUSD - giá sideway mượt mà
    
    LƯU Ý: Code dùng giờ LOCAL của máy. Nếu máy không ở VN, 
    cần điều chỉnh ASIAN_SESSION_START/END theo giờ local.
    """
    if not USE_ASIAN_SESSION_FILTER:
        return True  # Luôn cho phép nếu không filter
    
    now = datetime.now()
    current_hour = now.hour
    
    is_in_session = False
    if ASIAN_SESSION_START <= ASIAN_SESSION_END:
        is_in_session = ASIAN_SESSION_START <= current_hour < ASIAN_SESSION_END
    else:
        # Trường hợp qua nửa đêm
        is_in_session = current_hour >= ASIAN_SESSION_START or current_hour < ASIAN_SESSION_END
    
    # Log để debug timezone
    logger.debug(f"Asian Session Check: Current={current_hour}:00, Range={ASIAN_SESSION_START}:00-{ASIAN_SESSION_END}:00, Result={is_in_session}")
    
    return is_in_session


def check_sideways_m1(symbol):
    """
    Kiểm tra thị trường M5 có đang sideway không để chuyển sang M1 Scalping
    
    OPTIMIZED: Dùng cached M5 data thay vì fetch mới mỗi lần
    
    Logic thông minh:
    1. Adaptive Threshold: ADX < EMA(ADX, 50) = thị trường yếu hơn bình thường
    2. Slope Detection: ADX Slope < 0 = xu hướng đang kiệt sức
    
    Chế độ Phòng thủ (M1): ADX < EMA(ADX) HOẶC Slope < 0
    Chế độ Tấn công (M5): ADX > EMA(ADX) VÀ Slope > 0
    """
    if not USE_DUAL_BOT:
        return False
    
    # OPTIMIZED: Dùng cached data
    bars_needed = max(ADX_PERIOD + ADX_EMA_PERIOD + 10, SIDEWAY_MIN_CANDLES + ADX_PERIOD)
    df = get_cached_m5_data(symbol, bars_needed)
    
    if df is None or len(df) < ADX_PERIOD + 10:
        return False
    
    # Lấy ADX hiện tại (đã được tính trong cache)
    current_adx = df['adx'].iloc[-1]
    
    if pd.isna(current_adx):
        return False
    
    # === LOGIC 1: Adaptive Threshold ===
    is_below_adaptive = False
    adaptive_threshold = SIDEWAY_ADX_THRESHOLD  # Default fallback
    
    if USE_ADAPTIVE_ADX_THRESHOLD:
        # Dùng pre-computed ADX_EMA từ cache
        if 'adx_ema' in df.columns:
            adaptive_threshold = df['adx_ema'].iloc[-1]
            if pd.notna(adaptive_threshold):
                is_below_adaptive = current_adx < adaptive_threshold
            else:
                is_below_adaptive = current_adx < SIDEWAY_ADX_THRESHOLD
        else:
            is_below_adaptive = current_adx < SIDEWAY_ADX_THRESHOLD
    else:
        is_below_adaptive = current_adx < SIDEWAY_ADX_THRESHOLD
    
    # === LOGIC 2: Slope Detection ===
    is_slope_negative = False
    adx_slope = 0
    
    if USE_ADX_SLOPE:
        # Dùng pre-computed slope từ cache
        if 'adx_slope' in df.columns:
            adx_slope = df['adx_slope'].iloc[-1]
            if pd.notna(adx_slope):
                is_slope_negative = adx_slope < 0
    
    # === KẾT HỢP: Chế độ Phòng thủ nếu ADX yếu HOẶC xu hướng đang kiệt sức ===
    is_defense_mode = is_below_adaptive or is_slope_negative
    
    if is_defense_mode:
        reason_parts = []
        if is_below_adaptive:
            reason_parts.append(f"ADX={current_adx:.1f} < EMA={adaptive_threshold:.1f}")
        if is_slope_negative:
            reason_parts.append(f"Slope={adx_slope:.1f}")
        reason = ", ".join(reason_parts)
        logger.info(f"[{symbol}] ️ DEFENSE MODE (M1 Scalping) - {reason}")
    else:
        logger.debug(f"[{symbol}] ️ ATTACK MODE (M5 Trend) - ADX={current_adx:.1f} > EMA={adaptive_threshold:.1f}, Slope={adx_slope:.1f}")
    
    return is_defense_mode


def is_spread_safe(symbol, max_spread_pips=GRID_MAX_SPREAD_PIPS):
    """
    Kiểm tra Spread hiện tại có an toàn để giao dịch không.
    Spread được tính bằng (Ask - Bid) * Symbol Price Scale
    """
    if not USE_SPREAD_CHECK:
        return True
        
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return False
        
    # Spread trong MT5 là points (ví dụ XAUUSD 10 points = 1.0 USD)
    # Chúng ta quy đổi ra pips (1 pip = 0.1 USD cho Vàng)
    current_spread_points = symbol_info.spread
    
    # Với XAUUSD: 1 point = 0.01 USD. 1 pip = 0.1 USD = 10 points.
    # Với EURUSD: 1 point = 0.00001. 1 pip = 0.0001 = 10 points.
    current_spread_pips = current_spread_points / 10.0
    
    is_safe = current_spread_pips <= max_spread_pips
    
    if not is_safe:
        logger.warning(f"️ [{symbol}] Spread too high: {current_spread_pips:.1f} pips > {max_spread_pips} pips")
        
    return is_safe


def check_equity_protection():
    """
    Kiểm tra Equity Stop Loss - Bảo vệ tài khoản Cent khi sụt giảm vốn
    """
    if not USE_EQUITY_STOP:
        return True
        
    account_info = mt5.account_info()
    if account_info is None:
        return True
        
    balance = account_info.balance
    equity = account_info.equity
    
    if balance <= 0:
        return True
        
    drawdown_percent = (1 - (equity / balance)) * 100
    
    if drawdown_percent >= EQUITY_STOP_PERCENT:
        logger.error(f" EQUITY STOP TRIGGERED! Drawdown: {drawdown_percent:.1f}% >= {EQUITY_STOP_PERCENT}%")
        # Đóng toàn bộ các lệnh Grid (Magic + 2)
        close_all_grid_positions()
        return False
        
    return True


def close_all_grid_positions():
    """Đóng toàn bộ các vị thế đang mở của Grid Trading"""
    positions = mt5.positions_get()
    if positions:
        for p in positions:
            if p.magic == MAGIC_NUMBER + 2:
                symbol = p.symbol
                tick = mt5.symbol_info_tick(symbol)
                
                request = {
                    "action": mt5.TRADE_ACTION_DEAL,
                    "symbol": symbol,
                    "volume": p.volume,
                    "type": mt5.ORDER_TYPE_SELL if p.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY,
                    "position": p.ticket,
                    "price": tick.bid if p.type == mt5.ORDER_TYPE_BUY else tick.ask,
                    "deviation": 20,
                    "magic": MAGIC_NUMBER + 2,
                    "comment": "Equity Stop Loss",
                    "type_time": mt5.ORDER_TIME_GTC,
                    "type_filling": mt5.ORDER_FILLING_IOC,
                }
                result = mt5.order_send(request)
                if result.retcode == mt5.TRADE_RETCODE_DONE:
                    logger.info(f" Closed Grid Position {p.ticket} due to Equity Stop")
                else:
                    logger.error(f" Failed to close Grid Position {p.ticket}: {result.comment}")
    
    # Hủy toàn bộ lệnh chờ
    symbols = SYMBOLS_TO_TRADE if USE_MULTI_SYMBOL else [SYMBOL]
    for sym in symbols:
        cancel_all_grid_orders(sym)





# =============================================================================
# DYNAMIC ADX
# =============================================================================

def get_adaptive_adx_threshold(df):
    """Tính ADX threshold động dựa trên volatility"""
    if not USE_ADAPTIVE_ADX or df is None or len(df) < ADAPTIVE_ADX_LOOKBACK:
        return ADAPTIVE_ADX_BASE
    
    # Tính volatility
    volatility = (df['high'] - df['low']).iloc[-1]
    avg_volatility = (df['high'] - df['low']).tail(ADAPTIVE_ADX_LOOKBACK).mean()
    
    if avg_volatility == 0:
        return ADAPTIVE_ADX_BASE
    
    volatility_ratio = volatility / avg_volatility
    adjustment = (volatility_ratio - 1) * ADAPTIVE_ADX_BASE * ADAPTIVE_ADX_VOLATILITY_MULT
    
    threshold = ADAPTIVE_ADX_BASE + adjustment
    return max(15, min(35, round(threshold, 1)))


def get_dynamic_adx_threshold(symbol, df):
    """Kết hợp tất cả phương pháp để lấy ADX threshold tối ưu"""
    session = 'peak' if is_peak_session() else 'off_peak'
    
    # 1. Thử load từ Optimizer
    if USE_OPTIMIZED_ADX:
        optimal = load_optimal_adx(symbol, session)
        if optimal is not None:
            return optimal, 'OPTIMIZED'
    
    # 2. Dùng Adaptive threshold
    if USE_ADAPTIVE_ADX:
        adaptive = get_adaptive_adx_threshold(df)
        return adaptive, 'ADAPTIVE'
    
    # 3. Fallback to config
    return ADX_THRESHOLD, 'CONFIG'


def check_mtf_adx_confirmation(symbol, threshold):
    """
    Kiểm tra ADX từ nhiều timeframe
    OPTIMIZED: Giảm bars từ 50 → 20 (chỉ cần tính ADX cho bar cuối)
    """
    if not USE_MTF_ADX:
        return True, 0
    
    confirms = 0
    
    for tf_name, weight in MTF_TIMEFRAMES:
        tf = TF_MAP.get(tf_name, TIMEFRAME)
        # OPTIMIZED: Chỉ lấy 20 bars thay vì 50 (đủ cho ADX_PERIOD=14)
        bars_needed = ADX_PERIOD + 6
        rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars_needed)
        
        if rates is not None and len(rates) >= ADX_PERIOD:
            df_tf = pd.DataFrame(rates)
            adx_data = ta.adx(df_tf['high'], df_tf['low'], df_tf['close'], length=ADX_PERIOD)
            if adx_data is not None:
                adx_value = adx_data[f'ADX_{ADX_PERIOD}'].iloc[-1]
                if adx_value >= threshold:
                    confirms += 1
    
    return confirms >= MTF_MIN_CONFIRMS, confirms


# =============================================================================
# DE-LEVERAGING & COMPOUNDING
# =============================================================================

def get_deleverage_risk_percent():
    """Lấy % risk dựa trên balance (de-leveraging)"""
    if not USE_DELEVERAGE:
        return RISK_PERCENT
    
    balance = get_account_balance()
    
    for threshold, risk_pct in DELEVERAGE_THRESHOLDS:
        if balance > threshold:
            return risk_pct
    
    return RISK_PERCENT


def calculate_risk_usd(symbol):
    """Tính số tiền rủi ro với Compounding & De-leveraging & Session Filter"""
    balance = get_account_balance()
    
    if USE_COMPOUNDING:
        risk_pct = get_deleverage_risk_percent()
        risk = balance * (risk_pct / 100)
        logger.debug(f"💵 [{symbol}] COMPOUNDING: Balance=${balance:.2f} × {risk_pct}% = Risk=${risk:.2f}")
    else:
        # Dùng fixed risk với dynamic adjustment
        last_result = last_trade_results.get(symbol)
        if USE_DYNAMIC_RISK and last_result == "LOSS":
            risk = RISK_REDUCED
        else:
            risk = RISK_NORMAL
        logger.debug(f"💵 [{symbol}] FIXED RISK: ${risk:.2f}")
    
    # Apply session multiplier
    session_mult = get_session_multiplier()
    risk *= session_mult
    
    logger.info(f"💰 [{symbol}] Risk Calculation: Balance=${balance:.2f} → Risk=${risk:.2f} (Session mult: {session_mult}x)")
    
    return round(risk, 2)


# =============================================================================
# LẤY DỮ LIỆU VÀ TÍNH CHỈ BÁO
# =============================================================================

def get_candles_with_indicators(symbol):
    """
    Lấy dữ liệu nến và tính toán các chỉ báo cho một symbol
    OPTIMIZED: Sử dụng cached M5 data để giảm API calls
    """
    # OPTIMIZED: Reuse cached M5 data nếu TIMEFRAME = M5
    if TIMEFRAME == mt5.TIMEFRAME_M5:
        df = get_cached_m5_data(symbol, 250)
        if df is not None:
            df['symbol'] = symbol
            return df
    
    # Fallback: Fetch trực tiếp cho timeframes khác
    rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 0, 250)
    
    if rates is None or len(rates) == 0:
        logger.error(f" [{symbol}] Failed to get candle data")
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df['symbol'] = symbol
    
    # Tính các chỉ báo
    df['ema_200'] = ta.ema(df['close'], length=EMA_PERIOD)
    df['rsi'] = ta.rsi(df['close'], length=RSI_PERIOD)
    
    adx_data = ta.adx(df['high'], df['low'], df['close'], length=ADX_PERIOD)
    if adx_data is not None:
        df['adx'] = adx_data[f'ADX_{ADX_PERIOD}']
    else:
        df['adx'] = None
    
    return df


# =============================================================================
# PHÁT HIỆN MÔ HÌNH ENGULFING
# =============================================================================

def is_bearish_engulfing(df):
    """Kiểm tra mô hình Bearish Engulfing"""
    if len(df) < 3:
        return False
    
    candle_0 = df.iloc[-3]
    candle_1 = df.iloc[-2]
    return detect_bearish_engulfing(candle_1, candle_0)


def is_bullish_engulfing(df):
    """Kiểm tra mô hình Bullish Engulfing"""
    if len(df) < 3:
        return False
    
    candle_0 = df.iloc[-3]
    candle_1 = df.iloc[-2]
    return detect_bullish_engulfing(candle_1, candle_0)


# =============================================================================
# KIỂM TRA ĐIỀU KIỆN GIAO DỊCH
# =============================================================================

def check_trading_conditions(symbol, df):
    """Kiểm tra tất cả điều kiện để vào lệnh"""
    if df is None or len(df) < 3:
        return None, None
    
    candle_1 = df.iloc[-2]
    
    if pd.isna(candle_1['ema_200']) or pd.isna(candle_1['rsi']) or pd.isna(candle_1['adx']):
        logger.debug(f"[{symbol}]  Thiếu dữ liệu chỉ báo")
        return None, None
    
    # Dynamic ADX Threshold
    adx_threshold, adx_source = get_dynamic_adx_threshold(symbol, df)
    
    # Check ADX trending
    is_trending = candle_1['adx'] >= adx_threshold
    rsi_in_range = RSI_MIN <= candle_1['rsi'] <= RSI_MAX
    
    if not is_trending:
        logger.debug(f"[{symbol}]  ADX={candle_1['adx']:.1f} < Threshold={adx_threshold} (SIDEWAY)")
        return None, None
    
    if not rsi_in_range:
        logger.debug(f"[{symbol}]  RSI={candle_1['rsi']:.1f} ngoài range ({RSI_MIN}-{RSI_MAX})")
        return None, None
    
    # MTF ADX Confirmation
    if USE_MTF_ADX:
        mtf_confirmed, mtf_count = check_mtf_adx_confirmation(symbol, adx_threshold)
        if not mtf_confirmed:
            logger.debug(f"[{symbol}] MTF ADX not confirmed ({mtf_count}/{MTF_MIN_CONFIRMS})")
            return None, None
    
    # SELL Signal
    below_ema = candle_1['close'] < candle_1['ema_200']
    is_bearish = is_bearish_engulfing(df)
    is_bullish = is_bullish_engulfing(df)
    
    if below_ema and not is_bullish and is_bearish:
        logger.info(f" [{symbol}] SELL SIGNAL (ADX={candle_1['adx']:.1f}, Threshold={adx_threshold} [{adx_source}])")
        return "SELL", candle_1
    
    # BUY Signal
    above_ema = candle_1['close'] > candle_1['ema_200']
    if above_ema and is_bullish:
        logger.info(f" [{symbol}] BUY SIGNAL (ADX={candle_1['adx']:.1f}, Threshold={adx_threshold} [{adx_source}])")
        return "BUY", candle_1
    
    # Log lý do không có tín hiệu
    ema_status = "Dưới EMA" if below_ema else "Trên EMA"
    pattern_status = "Bearish Engulf" if is_bearish else ("Bullish Engulf" if is_bullish else "Không có pattern")
    logger.debug(f"[{symbol}] ⏸️  {ema_status} | {pattern_status} | ADX={candle_1['adx']:.1f} RSI={candle_1['rsi']:.1f}")
    
    return None, None


def execute_order(symbol, order_type, candle_1, risk_usd):
    """Thực hiện lệnh BUY hoặc SELL"""
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        logger.error(f" [{symbol}] Cannot get tick data")
        return None
    
    symbol_info = mt5.symbol_info(symbol)
    digits = symbol_info.digits
    
    if order_type == "SELL":
        entry_price = tick.bid
        sl_price = candle_1['high']
        sl_distance = sl_price - entry_price
        
        # Bảo vệ: SL phải ở trên entry price cho SELL
        if sl_distance <= 0:
            logger.warning(f"️ [{symbol}] SELL bị hủy: SL ({sl_price}) <= Entry ({entry_price})")
            return None
        
        tp_price = entry_price - (sl_distance * RR_RATIO)
        mt5_order_type = mt5.ORDER_TYPE_SELL
        comment = "Bearish Engulfing"
    else:  # BUY
        entry_price = tick.ask
        sl_price = candle_1['low']
        sl_distance = entry_price - sl_price
        
        # Bảo vệ: SL phải ở dưới entry price cho BUY
        if sl_distance <= 0:
            logger.warning(f"️ [{symbol}] BUY bị hủy: SL ({sl_price}) >= Entry ({entry_price})")
            return None
        
        tp_price = entry_price + (sl_distance * RR_RATIO)
        mt5_order_type = mt5.ORDER_TYPE_BUY
        comment = "Bullish Engulfing"
    
    # Làm tròn giá
    entry_price = round(entry_price, digits)
    sl_price = round(sl_price, digits)
    tp_price = round(tp_price, digits)
    
    lot = calculate_lot_size(symbol, entry_price, sl_price, risk_usd)
    if lot is None:
        return None
    
    logger.info(f" [{symbol}] {order_type} | Entry: {entry_price} | SL: {sl_price} | TP: {tp_price} | Risk: ${risk_usd} | Lot: {lot}")
    
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lot,
        "type": mt5_order_type,
        "price": entry_price,
        "sl": sl_price,
        "tp": tp_price,
        "deviation": DEVIATION,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    result = mt5.order_send(request)
    
    if result is None:
        logger.error(f" [{symbol}] Order failed: {mt5.last_error()}")
        return None
    
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        logger.error(f" [{symbol}] Order failed: {result.retcode} - {result.comment}")
        return None
    
    logger.info(f" [{symbol}] {order_type} executed | Order: {result.order} | Price: {result.price}")
    
    # Log to trade history
    trade_logger = get_trade_logger()
    trade_logger.log_order_open(
        symbol=symbol,
        magic=MAGIC_NUMBER,
        order_type=order_type,
        ticket=result.order,
        entry_price=result.price,
        sl=sl_price,
        tp=tp_price,
        lot=lot,
        signal=comment,
        comment=f"M5 Trend | ADX-based"
    )
    
    return result


# =============================================================================
# TÍNH TOÁN LOT SIZE

# =============================================================================
# M1 SCALPING - GRID TRADING (XAUUSD)
# =============================================================================

def get_grid_pending_orders(symbol):
    """Lấy danh sách pending orders của grid trading"""
    orders = mt5.orders_get(symbol=symbol)
    if orders is None:
        return []
    
    # Lọc orders có magic = MAGIC_NUMBER + 2 (Grid trading)
    grid_orders = [order for order in orders if order.magic == MAGIC_NUMBER + 2]
    return grid_orders


def cancel_all_grid_orders(symbol):
    """Hủy tất cả pending orders của grid"""
    grid_orders = get_grid_pending_orders(symbol)
    
    for order in grid_orders:
        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": order.ticket,
        }
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.debug(f"[{symbol}] Cancelled grid order #{order.ticket}")


def clear_all_pending_orders_on_startup():
    """
    Hủy TẤT CẢ pending orders khi khởi động bot
    Áp dụng cho tất cả symbols và tất cả magic numbers của bot
    """
    # Lấy tất cả pending orders
    orders = mt5.orders_get()
    
    if orders is None or len(orders) == 0:
        logger.info(" No pending orders to clear on startup")
        return 0
    
    # Lọc orders của bot (MAGIC_NUMBER và MAGIC_NUMBER + 2 cho Grid)
    bot_orders = [o for o in orders if o.magic in [MAGIC_NUMBER, MAGIC_NUMBER + 2]]
    
    if len(bot_orders) == 0:
        logger.info(" No bot pending orders to clear on startup")
        return 0
    
    cancelled_count = 0
    
    for order in bot_orders:
        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": order.ticket,
        }
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.debug(f" Cleared pending order #{order.ticket} ({order.symbol})")
            cancelled_count += 1
        else:
            logger.warning(f" Failed to clear order #{order.ticket}: {result.retcode if result else 'None'}")
    
    logger.info(f" STARTUP: Cleared {cancelled_count}/{len(bot_orders)} pending orders")
    return cancelled_count


def setup_grid_orders(symbol, current_price, risk_usd):
    """
    Đặt lưới lệnh chờ (pending orders) cho XAUUSD:
    - BUY LIMIT phía dưới giá hiện tại
    - SELL LIMIT phía trên giá hiện tại
    - Số lệnh thay đổi động theo volatility (6-10 lệnh)
    """
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        logger.error(f" [{symbol}] Cannot get symbol info for Grid")
        return None
    
    digits = symbol_info.digits
    point = symbol_info.point
    pip_value = 10 * point  # 1 pip = 10 points cho XAUUSD
    
    # Khoảng cách grid
    grid_spacing = GRID_SPACING_PIPS * pip_value
    tp_distance = GRID_TP_PIPS * pip_value
    sl_distance = GRID_SL_PIPS * pip_value
    
    # Lấy số levels động dựa trên ATR
    dynamic_levels = get_dynamic_grid_levels(symbol)
    
    # Risk cho mỗi lệnh grid (chia đều cho cả 2 phía)
    risk_per_grid = (risk_usd * M1_RISK_MULTIPLIER) / (dynamic_levels * 2)
    
    # Hủy các lệnh grid cũ trước
    cancel_all_grid_orders(symbol)
    
    orders_placed = 0
    
    logger.info(f"[{symbol}] Setting up Grid with {dynamic_levels} levels/side ({dynamic_levels*2} orders total)")
    
    # Đặt BUY LIMIT phía dưới
    for i in range(1, dynamic_levels + 1):
        if orders_placed >= GRID_MAX_ORDERS:
            break
        
        entry_price = current_price - (grid_spacing * i)
        sl_price = entry_price - sl_distance
        tp_price = entry_price + tp_distance
        
        # Làm tròn
        entry_price = round(entry_price, digits)
        sl_price = round(sl_price, digits)
        tp_price = round(tp_price, digits)
        
        # Tính lot size
        lot = calculate_lot_size(symbol, entry_price, sl_price, risk_per_grid)
        if lot is None:
            continue
        
        lot = lot * GRID_LOT_MULTIPLIER
        lot = round(lot, 2)
        
        # Đảm bảo lot >= volume_min
        if lot < symbol_info.volume_min:
            lot = symbol_info.volume_min
        
        request = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": lot,
            "type": mt5.ORDER_TYPE_BUY_LIMIT,
            "price": entry_price,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": DEVIATION,
            "magic": MAGIC_NUMBER + 2,  # Magic +2 cho Grid
            "comment": f"Grid BUY L{i}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }
        
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f" [{symbol}] Grid BUY LIMIT L{i} @ {entry_price} | Lot: {lot}")
            
            # Log to trade history
            trade_logger = get_trade_logger()
            trade_logger.log_order_open(
                symbol=symbol,
                magic=MAGIC_NUMBER + 2,
                order_type="BUY_LIMIT",
                ticket=result.order,
                entry_price=entry_price,
                sl=sl_price,
                tp=tp_price,
                lot=lot,
                signal=f"Grid BUY L{i}",
                comment="M1 Grid Trading"
            )
            
            orders_placed += 1
    
    # Đặt SELL LIMIT phía trên
    for i in range(1, dynamic_levels + 1):
        if orders_placed >= GRID_MAX_ORDERS:
            break
        
        entry_price = current_price + (grid_spacing * i)
        sl_price = entry_price + sl_distance
        tp_price = entry_price - tp_distance
        
        # Làm tròn
        entry_price = round(entry_price, digits)
        sl_price = round(sl_price, digits)
        tp_price = round(tp_price, digits)
        
        # Tính lot size
        lot = calculate_lot_size(symbol, entry_price, sl_price, risk_per_grid)
        if lot is None:
            continue
        
        lot = lot * GRID_LOT_MULTIPLIER
        lot = round(lot, 2)
        
        # Đảm bảo lot >= volume_min
        if lot < symbol_info.volume_min:
            lot = symbol_info.volume_min
        
        request = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": lot,
            "type": mt5.ORDER_TYPE_SELL_LIMIT,
            "price": entry_price,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": DEVIATION,
            "magic": MAGIC_NUMBER + 2,
            "comment": f"Grid SELL L{i}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }
        
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f" [{symbol}] Grid SELL LIMIT L{i} @ {entry_price} | Lot: {lot}")
            
            # Log to trade history
            trade_logger = get_trade_logger()
            trade_logger.log_order_open(
                symbol=symbol,
                magic=MAGIC_NUMBER + 2,
                order_type="SELL_LIMIT",
                ticket=result.order,
                entry_price=entry_price,
                sl=sl_price,
                tp=tp_price,
                lot=lot,
                signal=f"Grid SELL L{i}",
                comment="M1 Grid Trading"
            )
            
            orders_placed += 1
    
    logger.info(f" [{symbol}] Grid setup complete: {orders_placed} pending orders")
    return orders_placed


def get_dynamic_max_distance(symbol):
    """
    Tính toán GRID_MAX_DISTANCE động dựa trên ATR (Average True Range)
    
    Logic:
    - Lấy ATR 14 nến M5 gần nhất
    - Max Distance = ATR * multiplier
    - Clamp trong khoảng [MIN, MAX]
    
    Lợi ích:
    - Thị trường sideway (ATR thấp): Max Distance nhỏ → Hủy lệnh xa sớm
    - Thị trường volatile (ATR cao): Max Distance lớn → Giữ lệnh xa hơn
    """
    # Lấy cached M5 data
    df = get_cached_m5_data(symbol, 50)
    
    if df is None or len(df) < 20:
        return GRID_MAX_DISTANCE_PIPS  # Fallback
    
    # Tính ATR manually (True Range)
    df['tr'] = df.apply(
        lambda row: max(
            row['high'] - row['low'],
            abs(row['high'] - df['close'].shift(1).loc[row.name]) if row.name > 0 else row['high'] - row['low'],
            abs(row['low'] - df['close'].shift(1).loc[row.name]) if row.name > 0 else row['high'] - row['low']
        ), axis=1
    )
    
    # ATR 14 periods
    atr = df['tr'].tail(14).mean()
    
    # Convert ATR to pips
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return GRID_MAX_DISTANCE_PIPS
    
    point = symbol_info.point
    pip_value = 10 * point
    atr_pips = atr / pip_value
    
    # Calculate dynamic max distance
    dynamic_max_distance = atr_pips * GRID_DISTANCE_ATR_MULTIPLIER
    
    # Clamp to MIN/MAX range
    dynamic_max_distance = max(GRID_MAX_DISTANCE_MIN, min(GRID_MAX_DISTANCE_MAX, dynamic_max_distance))
    
    logger.debug(f"[{symbol}] Dynamic Max Distance: ATR={atr_pips:.0f} pips → Max={dynamic_max_distance:.0f} pips")
    
    return dynamic_max_distance


def get_dynamic_grid_levels(symbol):
    """
    Tính toán GRID_LEVELS động dựa trên ATR (Average True Range)
    
    Logic:
    - ATR thấp (sideway): Nhiều levels (5 mỗi phía = 10 lệnh)
    - ATR cao (trending): Ít levels (3 mỗi phía = 6 lệnh)
    
    Lý do:
    - Sideway: Grid hoạt động tốt → tăng số lệnh để bắt nhiều swing
    - Trending: Grid có thể lỗ → giảm số lệnh để hạn chế risk
    """
    # Lấy cached M5 data
    df = get_cached_m5_data(symbol, 50)
    
    if df is None or len(df) < 20:
        return GRID_LEVELS  # Fallback
    
    # Tính ATR manually (True Range)
    df['tr'] = df.apply(
        lambda row: max(
            row['high'] - row['low'],
            abs(row['high'] - df['close'].shift(1).loc[row.name]) if row.name > 0 else row['high'] - row['low'],
            abs(row['low'] - df['close'].shift(1).loc[row.name]) if row.name > 0 else row['high'] - row['low']
        ), axis=1
    )
    
    # ATR 14 periods
    atr = df['tr'].tail(14).mean()
    
    # Lấy ATR trung bình 50 nến để so sánh
    avg_atr = df['tr'].tail(50).mean()
    
    if avg_atr == 0:
        return GRID_LEVELS
    
    # Tỷ lệ ATR hiện tại so với trung bình
    atr_ratio = atr / avg_atr
    
    # Convert ATR to pips for logging
    symbol_info = mt5.symbol_info(symbol)
    point = symbol_info.point if symbol_info else 0.01
    pip_value = 10 * point
    atr_pips = atr / pip_value
    
    # Logic ngược: ATR thấp → nhiều levels, ATR cao → ít levels
    # atr_ratio < 0.8 (sideway): MAX levels
    # atr_ratio > 1.2 (volatile): MIN levels
    if atr_ratio <= 0.8:
        # Thị trường rất sideway → nhiều lệnh nhất
        levels = GRID_LEVELS_MAX
    elif atr_ratio >= 1.2:
        # Thị trường volatile → ít lệnh nhất
        levels = GRID_LEVELS_MIN
    else:
        # Linear interpolation giữa MIN và MAX
        # atr_ratio từ 0.8 → 1.2, levels từ MAX → MIN
        normalized = (atr_ratio - 0.8) / (1.2 - 0.8)  # 0 → 1
        levels = GRID_LEVELS_MAX - int(normalized * (GRID_LEVELS_MAX - GRID_LEVELS_MIN))
    
    logger.debug(f"[{symbol}] Dynamic Grid Levels: ATR={atr_pips:.0f} pips (ratio={atr_ratio:.2f}) → {levels} levels/side ({levels*2} total)")
    
    return levels


def manage_grid_positions(symbol):
    """
    Quản lý grid positions:
    - Kiểm tra các lệnh đã khớp
    - Đặt lại lệnh grid nếu cần
    - Hủy lệnh chờ xa giá hiện tại (dynamic distance)
    """
    # Lấy giá hiện tại
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return 0, 0
    
    current_price = (tick.ask + tick.bid) / 2
    
    # Lấy symbol info
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return 0, 0
    
    point = symbol_info.point
    pip_value = 10 * point  # 1 pip = 10 points cho XAUUSD
    
    # Tính dynamic max distance dựa trên ATR
    dynamic_max_distance_pips = get_dynamic_max_distance(symbol)
    max_distance = dynamic_max_distance_pips * pip_value
    
    # Kiểm tra và hủy lệnh chờ xa
    pending = get_grid_pending_orders(symbol)
    cancelled_count = 0
    
    for order in pending:
        distance = abs(order.price_open - current_price)
        distance_pips = distance / pip_value
        
        if distance > max_distance:
            # Hủy lệnh xa
            request = {
                "action": mt5.TRADE_ACTION_REMOVE,
                "order": order.ticket,
            }
            result = mt5.order_send(request)
            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(f"[{symbol}] Hủy lệnh #{order.ticket} (cách giá {distance_pips:.0f} pips > {dynamic_max_distance_pips:.0f} pips)")
                cancelled_count += 1
    
    if cancelled_count > 0:
        # Cập nhật lại danh sách pending sau khi hủy
        pending = get_grid_pending_orders(symbol)
    
    # Lấy positions
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        positions = []
    
    # Lọc positions của grid
    grid_positions = [p for p in positions if p.magic == MAGIC_NUMBER + 2]
    
    # Log số lượng positions hiện tại với chi tiết P/L
    if len(grid_positions) > 0:
        total_profit = sum([p.profit for p in grid_positions])
        logger.info(f"[{symbol}] Grid: {len(grid_positions)} positions, Total P/L: ${total_profit:.2f}")
        
        # Log từng position
        for p in grid_positions:
            direction = "BUY" if p.type == mt5.ORDER_TYPE_BUY else "SELL"
            profit_str = f"+${p.profit:.2f}" if p.profit >= 0 else f"-${abs(p.profit):.2f}"
            logger.debug(f"  #{p.ticket} {direction} {p.volume} @ {p.price_open:.2f} | P/L: {profit_str}")
    
    # Log số lượng pending orders
    logger.info(f"[{symbol}] Grid: {len(pending)} pending orders" + 
                (f" ({cancelled_count} cancelled)" if cancelled_count > 0 else ""))
    
    # Log Grid status to trade history (every check)
    if len(grid_positions) > 0 or len(pending) > 0:
        trade_logger = get_trade_logger()
        trade_logger.log_grid_status(
            symbol=symbol,
            num_positions=len(grid_positions),
            num_pending=len(pending),
            total_profit=total_profit if len(grid_positions) > 0 else 0.0,
            comment=f"Cancelled: {cancelled_count}" if cancelled_count > 0 else ""
        )
    
    return len(grid_positions), len(pending)


def adjust_grid_orders_dynamic(symbol):
    """
    Dời lệnh chờ động dựa trên giá hiện tại và thân nến M1
    
    Logic:
    1. Lấy N nến M1 gần nhất để xác định vùng giao động
    2. BUY LIMIT: Đặt dưới mức Low gần nhất một khoảng offset
    3. SELL LIMIT: Đặt trên mức High gần nhất một khoảng offset
    4. Chỉ dời nếu giá hiện tại cách lệnh >= threshold
    
    Lợi ích:
    - Lệnh bám sát vùng hỗ trợ/kháng cự ngắn hạn
    - Tránh đặt lệnh tại vùng giá giữa không có ý nghĩa kỹ thuật
    - Tăng xác suất khớp lệnh tại điểm đảo chiều
    """
    if not USE_DYNAMIC_GRID_ADJUSTMENT:
        return 0
    
    # Lấy nến M1
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, GRID_LOOKBACK_CANDLES + 1)
    if rates is None or len(rates) < GRID_LOOKBACK_CANDLES:
        return 0
    
    # Chuyển sang DataFrame
    df = pd.DataFrame(rates)
    
    # Lấy symbol info
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return 0
    
    point = symbol_info.point
    pip_value = 10 * point
    digits = symbol_info.digits
    
    # Tính vùng High/Low từ N nến gần nhất (bỏ nến đang chạy)
    lookback_candles = df.iloc[-GRID_LOOKBACK_CANDLES-1:-1]
    recent_high = lookback_candles['high'].max()
    recent_low = lookback_candles['low'].min()
    avg_body = (lookback_candles['close'] - lookback_candles['open']).abs().mean()
    
    # Bỏ qua nếu thân nến quá nhỏ (thị trường không có hướng rõ ràng)
    avg_body_pips = avg_body / pip_value
    if avg_body_pips < GRID_MIN_CANDLE_BODY_PIPS:
        logger.debug(f"[{symbol}] Skip dynamic grid: avg body {avg_body_pips:.1f} pips < {GRID_MIN_CANDLE_BODY_PIPS} pips")
        return 0
    
    # Tính giá đặt lệnh mới
    offset = GRID_CANDLE_BODY_OFFSET_PIPS * pip_value
    new_buy_price = round(recent_low - offset, digits)
    new_sell_price = round(recent_high + offset, digits)
    
    # Lấy giá hiện tại
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return 0
    current_price = (tick.bid + tick.ask) / 2
    
    # Lấy pending orders
    pending = get_grid_pending_orders(symbol)
    if len(pending) == 0:
        return 0
    
    threshold = GRID_REPOSITION_THRESHOLD_PIPS * pip_value
    repositioned = 0
    
    for order in pending:
        old_price = order.price_open
        
        # Xác định loại lệnh và giá mới tương ứng
        if order.type == mt5.ORDER_TYPE_BUY_LIMIT:
            new_price = new_buy_price
            # Chỉ dời nếu lệnh hiện tại cách giá mới >= threshold
            if abs(old_price - new_price) < threshold:
                continue
            # Đảm bảo BUY LIMIT nằm dưới giá hiện tại
            if new_price >= current_price:
                logger.debug(f"[{symbol}] Skip BUY LIMIT reposition: new price {new_price:.2f} >= current {current_price:.2f}")
                continue
                
        elif order.type == mt5.ORDER_TYPE_SELL_LIMIT:
            new_price = new_sell_price
            # Chỉ dời nếu lệnh hiện tại cách giá mới >= threshold
            if abs(old_price - new_price) < threshold:
                continue
            # Đảm bảo SELL LIMIT nằm trên giá hiện tại
            if new_price <= current_price:
                logger.debug(f"[{symbol}] Skip SELL LIMIT reposition: new price {new_price:.2f} <= current {current_price:.2f}")
                continue
        else:
            continue
        
        # Tính SL/TP mới
        sl_distance = GRID_SL_PIPS * pip_value
        tp_distance = GRID_TP_PIPS * pip_value
        
        if order.type == mt5.ORDER_TYPE_BUY_LIMIT:
            new_sl = round(new_price - sl_distance, digits)
            new_tp = round(new_price + tp_distance, digits)
        else:
            new_sl = round(new_price + sl_distance, digits)
            new_tp = round(new_price - tp_distance, digits)
        
        # Dời lệnh
        request = {
            "action": mt5.TRADE_ACTION_MODIFY,
            "order": order.ticket,
            "price": new_price,
            "sl": new_sl,
            "tp": new_tp,
            "type_time": mt5.ORDER_TIME_GTC,
        }
        
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            direction = "BUY" if order.type == mt5.ORDER_TYPE_BUY_LIMIT else "SELL"
            old_pips = (old_price - current_price) / pip_value if order.type == mt5.ORDER_TYPE_BUY_LIMIT else (current_price - old_price) / pip_value
            new_pips = (new_price - current_price) / pip_value if order.type == mt5.ORDER_TYPE_BUY_LIMIT else (current_price - new_price) / pip_value
            logger.info(f"🔄 [{symbol}] REPOSITION {direction} #{order.ticket}: {old_price:.2f} → {new_price:.2f} (from {abs(old_pips):.0f} to {abs(new_pips):.0f} pips)")
            repositioned += 1
        else:
            error_code = result.retcode if result else "None"
            logger.warning(f"⚠️ [{symbol}] Reposition failed #{order.ticket}: {error_code}")
    
    return repositioned


# =============================================================================


def calculate_lot_size(symbol, entry_price, sl_price, risk_usd):
    """Tính toán Lot size dựa trên số tiền rủi ro"""
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        logger.error(f"❌ Cannot get symbol info for {symbol}")
        return None
    
    tick_value = symbol_info.trade_tick_value
    tick_size = symbol_info.trade_tick_size
    volume_min = symbol_info.volume_min
    volume_max = symbol_info.volume_max
    volume_step = symbol_info.volume_step
    
    sl_distance = abs(sl_price - entry_price)
    sl_distance_points = sl_distance / tick_size
    
    if sl_distance_points == 0:
        return None
    
    # Tính lot size dựa trên risk
    calculated_lot = risk_usd / (sl_distance_points * tick_value)
    
    # Debug log
    logger.debug(f"📊 [{symbol}] LOT CALC: risk=${risk_usd:.2f}, SL_dist={sl_distance:.4f}, SL_points={sl_distance_points:.0f}, tick_val={tick_value}, raw_lot={calculated_lot:.4f}")
    
    lot = round(calculated_lot / volume_step) * volume_step
    lot = round(lot, 2)
    
    # Clamp trong khoảng cho phép
    lot = max(volume_min, min(volume_max, lot))
    
    # GIỚI HẠN AN TOÀN: Với tài khoản nhỏ ($2000), lot tối đa = 0.02 cho Grid
    # Điều này bảo vệ khỏi tính toán sai tick_value trên tài khoản Cent
    balance = get_account_balance()
    if balance < 5000:
        max_safe_lot = 0.02  # Lot tối đa cho tài khoản < $5000
        if lot > max_safe_lot:
            logger.warning(f"⚠️ [{symbol}] Lot {lot} GIẢM xuống {max_safe_lot} (Bảo vệ tài khoản nhỏ)")
            lot = max_safe_lot
    
    return lot


# =============================================================================
# KIỂM TRA VỊ THẾ MỞ
# =============================================================================

def has_open_position(symbol):
    """Kiểm tra có lệnh đang mở cho symbol không"""
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        return False
    
    bot_positions = [p for p in positions if p.magic == MAGIC_NUMBER]
    return len(bot_positions) > 0


# =============================================================================
# TRAILING STOP - DỜI SL THEO GIÁ KHI CÓ LỜI
# =============================================================================

def manage_trailing_stop(symbol):
    """
    Quản lý Trailing Stop cho các positions đang mở
    
    Logic CẢI TIẾN:
    1. Kiểm tra profit >= TRAILING_ACTIVATION_PIPS
    2. Nếu đủ điều kiện, tính SL mới = giá hiện tại - TRAILING_DISTANCE_PIPS
    3. Dời SL NGAY nếu SL mới tốt hơn SL cũ (không cần chờ lock profit)
    4. Giữ TP cố định (không dời TP để tránh miss target)
    """
    if not USE_TRAILING_STOP:
        return
    
    positions = mt5.positions_get(symbol=symbol)
    if positions is None or len(positions) == 0:
        return
    
    # Lọc positions của M5 bot VÀ Grid (M1)
    bot_positions = [p for p in positions if p.magic in [MAGIC_NUMBER, MAGIC_NUMBER + 2]]
    
    if len(bot_positions) == 0:
        return
    
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return
    
    point = symbol_info.point
    pip_value = 10 * point  # 1 pip = 10 points
    digits = symbol_info.digits
    
    # Convert pips to price distance
    activation_distance = TRAILING_ACTIVATION_PIPS * pip_value
    trailing_distance = TRAILING_DISTANCE_PIPS * pip_value
    step_distance = TRAILING_STEP_PIPS * pip_value
    
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return
    
    for pos in bot_positions:
        entry_price = pos.price_open
        current_sl = pos.sl
        current_tp = pos.tp
        
        # Xác định loại trade (M5 hay Grid)
        trade_type = "M5" if pos.magic == MAGIC_NUMBER else "Grid"
        
        if pos.type == mt5.ORDER_TYPE_BUY:
            # BUY: Profit = bid - entry
            current_price = tick.bid
            profit_distance = current_price - entry_price
            profit_pips = profit_distance / pip_value
            
            # Kiểm tra đủ điều kiện kích hoạt trailing
            if profit_distance >= activation_distance:
                # SL mới = giá hiện tại - trailing distance
                new_sl = current_price - trailing_distance
                new_sl = round(new_sl, digits)
                
                # Tính khoảng cách SL sẽ thay đổi
                sl_improvement = new_sl - current_sl
                
                # Dời nếu SL mới TỐT HƠN SL cũ và đủ step
                # Điều kiện đơn giản: new_sl > current_sl (SL được nâng lên)
                if new_sl > current_sl and sl_improvement >= step_distance:
                    request = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "symbol": symbol,
                        "position": pos.ticket,
                        "sl": new_sl,
                        "tp": current_tp,  # GIỮ NGUYÊN TP
                    }
                    
                    result = mt5.order_send(request)
                    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                        sl_from_entry = (new_sl - entry_price) / pip_value
                        status = f"Lock +{sl_from_entry:.0f} pips" if new_sl > entry_price else f"Reduce risk {sl_from_entry:.0f} pips"
                        logger.info(f"📈 [{symbol}] TRAILING {trade_type} BUY #{pos.ticket}: SL {current_sl:.2f} → {new_sl:.2f} | Profit: +{profit_pips:.0f} pips | {status}")
                    else:
                        logger.warning(f"⚠️ [{symbol}] Trailing failed: {result.retcode if result else 'None'}")
        
        elif pos.type == mt5.ORDER_TYPE_SELL:
            # SELL: Profit = entry - ask
            current_price = tick.ask
            profit_distance = entry_price - current_price
            profit_pips = profit_distance / pip_value
            
            # Kiểm tra đủ điều kiện kích hoạt trailing
            if profit_distance >= activation_distance:
                # SL mới = giá hiện tại + trailing distance
                new_sl = current_price + trailing_distance
                new_sl = round(new_sl, digits)
                
                # Tính khoảng cách SL sẽ thay đổi
                sl_improvement = current_sl - new_sl
                
                # Dời nếu SL mới TỐT HƠN SL cũ và đủ step
                # Điều kiện đơn giản: new_sl < current_sl (SL được kéo xuống)
                if new_sl < current_sl and sl_improvement >= step_distance:
                    request = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "symbol": symbol,
                        "position": pos.ticket,
                        "sl": new_sl,
                        "tp": current_tp,  # GIỮ NGUYÊN TP
                    }
                    
                    result = mt5.order_send(request)
                    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                        sl_from_entry = (entry_price - new_sl) / pip_value
                        status = f"Lock +{sl_from_entry:.0f} pips" if new_sl < entry_price else f"Reduce risk {sl_from_entry:.0f} pips"
                        logger.info(f"📉 [{symbol}] TRAILING {trade_type} SELL #{pos.ticket}: SL {current_sl:.2f} → {new_sl:.2f} | Profit: +{profit_pips:.0f} pips | {status}")
                    else:
                        logger.warning(f"⚠️ [{symbol}] Trailing failed: {result.retcode if result else 'None'}")


def check_last_trade_result(symbol):
    """Kiểm tra kết quả lệnh cuối cùng của symbol và log vào trade history"""
    global last_trade_results
    
    from_date = datetime.now() - timedelta(days=7)
    deals = mt5.history_deals_get(from_date, datetime.now(), group=symbol)
    
    if deals is None or len(deals) == 0:
        return
    
    # Lấy deals của bot (M5 trades)
    bot_deals = [d for d in deals if d.magic == MAGIC_NUMBER and d.entry == mt5.DEAL_ENTRY_OUT]
    
    if len(bot_deals) == 0:
        return
    
    last_deal = bot_deals[-1]
    
    # Tìm deal entry tương ứng
    entry_deals = [d for d in deals if d.magic == MAGIC_NUMBER and d.position_id == last_deal.position_id and d.entry == mt5.DEAL_ENTRY_IN]
    
    if len(entry_deals) > 0:
        entry_deal = entry_deals[-1]
        duration_minutes = (last_deal.time - entry_deal.time) / 60
        
        # Xác định order type và status
        order_type = "BUY" if entry_deal.type == mt5.ORDER_TYPE_BUY else "SELL"
        status = "WIN" if last_deal.profit > 0 else ("LOSS" if last_deal.profit < 0 else "BREAKEVEN")
        
        # Log to trade history
        trade_logger = get_trade_logger()
        trade_logger.log_order_close(
            symbol=symbol,
            magic=MAGIC_NUMBER,
            order_type=order_type,
            ticket=last_deal.position_id,
            entry_price=entry_deal.price,
            exit_price=last_deal.price,
            profit=last_deal.profit,
            duration_minutes=duration_minutes,
            signal=entry_deal.comment if entry_deal.comment else "Unknown",
            status=status,
            comment=f"M5 Trade | {last_deal.comment if last_deal.comment else ''}"
        )
    
    if last_deal.profit > 0:
        if last_trade_results.get(symbol) != "WIN":
            last_trade_results[symbol] = "WIN"
            logger.info(f" [{symbol}] Last trade PROFIT: ${last_deal.profit:.2f}")
    else:
        if last_trade_results.get(symbol) != "LOSS":
            last_trade_results[symbol] = "LOSS"
            logger.info(f" [{symbol}] Last trade LOSS: ${last_deal.profit:.2f}")


# =============================================================================
# VÒNG LẶP CHÍNH
# =============================================================================

def process_symbol(symbol, last_candle_times):
    """Xử lý giao dịch cho một symbol"""
    df = get_candles_with_indicators(symbol)
    
    if df is None:
        return last_candle_times
    
    current_candle_time = df.iloc[-2]['time']
    
    # Chỉ xử lý khi có nến mới đóng
    if current_candle_time == last_candle_times.get(symbol):
        return last_candle_times
    
    last_candle_times[symbol] = current_candle_time
    logger.debug(f"[{symbol}] ️  Nến mới đóng: {current_candle_time.strftime('%H:%M')}")
    
    # Kiểm tra có lệnh đang mở không
    if has_open_position(symbol):
        logger.debug(f"[{symbol}] ⏸️  Có lệnh đang mở, bỏ qua")
        return last_candle_times
    
    # Kiểm tra điều kiện giao dịch
    signal, candle_1 = check_trading_conditions(symbol, df)
    
    if signal:
        risk_usd = calculate_risk_usd(symbol)
        result = execute_order(symbol, signal, candle_1, risk_usd)
        if result:
            logger.info(f" [{symbol}] {signal} trade executed!")
    
    return last_candle_times


def process_m1_scalping(symbol, last_candle_times_m1, risk_usd):
    """
    Xử lý M1 scalping cho symbol
    - XAUUSD: Grid Trading
    """
    # Lấy dữ liệu M1 (lấy dư ra tí để tính RSI nếu cần, mặc dù Grid chưa dùng)
    rates_m1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, RSI_PERIOD + 20)
    
    if rates_m1 is None or len(rates_m1) == 0:
        logger.error(f" [{symbol}] Failed to get M1 data")
        return last_candle_times_m1
    
    df_m1 = pd.DataFrame(rates_m1)
    df_m1['time'] = pd.to_datetime(df_m1['time'], unit='s')
    
    current_candle_time_m1 = df_m1.iloc[-2]['time']
    
    # Chỉ xử lý khi có nến M1 mới đóng
    if current_candle_time_m1 == last_candle_times_m1.get(symbol):
        return last_candle_times_m1
    
    last_candle_times_m1[symbol] = current_candle_time_m1
    
    # Chỉ áp dụng M1 Scalping cho XAUUSD (Grid Trading)
    # Dùng 'in' để hỗ trợ các ký tự suffix như XAUUSDm, XAUUSD.ecn...
    if "XAUUSD" in symbol.upper():
        # Grid Trading Strategy
        logger.info(f"[{symbol}]  Checking M1 Grid Trading...")
        
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return last_candle_times_m1
        
        current_price = (tick.ask + tick.bid) / 2
        
        # Kiểm tra Equity Protection cho tài khoản Cent
        if not check_equity_protection():
            return last_candle_times_m1
            
        # Kiểm tra grid status
        num_positions, num_pending = manage_grid_positions(symbol)
        
        # Lấy số levels động hiện tại
        dynamic_levels = get_dynamic_grid_levels(symbol)
        
        # Nếu chưa có grid hoặc grid đã ít lệnh, setup lại
        if num_pending < dynamic_levels:
            # KIỂM TRA SPREAD TRƯỚC KHI SETUP GRID MỚI
            if is_spread_safe(symbol):
                logger.info(f"📊 [{symbol}] Setting up M1 Grid Trading...")
                setup_grid_orders(symbol, current_price, risk_usd)
            else:
                logger.info(f"⏳ [{symbol}] Spread giãn rộng, hoãn setup Grid...")
        else:
            # Grid đã có đủ lệnh - Điều chỉnh động theo giá và nến
            repositioned = adjust_grid_orders_dynamic(symbol)
            if repositioned > 0:
                logger.info(f"🔄 [{symbol}] Đã dời {repositioned} lệnh chờ theo thân nến M1")

    
    return last_candle_times_m1


def process_symbol_dual_mode(symbol, last_candle_times, last_candle_times_m1):
    """
    Dual-mode processing: Tự động chuyển đổi giữa M5 và M1
    
    Logic:
    1. Kiểm tra M5 có sideway không (ADX < threshold)
    2. Kiểm tra có phải Asian Session không
    3. Nếu cả 2 điều kiện đúng → M1 Scalping
    4. Nếu không → M5 Trend Following
    """
    
    logger.info(f"[{symbol}]  DUAL MODE CHECK...")
    
    # Kiểm tra điều kiện M1 Scalping
    is_sideways = check_sideways_m1(symbol)
    is_asian = is_asian_session()
    
    # Log điều kiện M1
    logger.info(f"[{symbol}] M1 Check: Dual={USE_DUAL_BOT}, Sideways={is_sideways}, Asian={is_asian}")
    
    if USE_DUAL_BOT and is_sideways and is_asian:
        # Chế độ M1 Scalping
        logger.info(f"[{symbol}]  M1 SCALPING MODE (Sideways + Asian Session)")
        
        risk_usd = calculate_risk_usd(symbol)
        last_candle_times_m1 = process_m1_scalping(symbol, last_candle_times_m1, risk_usd)
        
        return last_candle_times, last_candle_times_m1
    else:
        # Chế độ M5 Trend Following (original logic)
        if is_sideways and not is_asian:
            logger.info(f"[{symbol}] ️ M5 MODE (Sideways but NOT Asian Session)")
        elif not is_sideways and is_asian:
            logger.info(f"[{symbol}]  M5 MODE (Trending in Asian Session)")
        elif is_sideways and is_asian:
            logger.warning(f"[{symbol}] ️ M1 conditions met but USE_DUAL_BOT={USE_DUAL_BOT}")
        else:
            logger.debug(f"[{symbol}]  M5 MODE (Trending)")
        
        last_candle_times = process_symbol(symbol, last_candle_times)
        
        return last_candle_times, last_candle_times_m1


def main():
    """M1 Grid Trading Bot - Chỉ chạy Grid Trading"""
    global current_balance
    
    logger.info("=" * 70)
    logger.info("🤖 M1 GRID TRADING BOT STARTED")
    logger.info("=" * 70)
    
    # Xác định symbols (chỉ XAUUSD hỗ trợ Grid Trading)
    if USE_MULTI_SYMBOL:
        symbols = [s for s in SYMBOLS_TO_TRADE if "XAUUSD" in s.upper()]
    else:
        symbols = [SYMBOL] if "XAUUSD" in SYMBOL.upper() else []
    
    if not symbols:
        logger.error("❌ Grid Trading chỉ hỗ trợ XAUUSD. Vui lòng cấu hình SYMBOL = 'XAUUSDm' trong config.py")
        return
    
    logger.info(f"📊 Symbols: {', '.join(symbols)}")
    logger.info(f"⏱️  Timeframe: M1 Grid Trading ONLY")
    
    # Hiển thị giờ hiện tại
    now = datetime.now()
    logger.info(f"⏰ System Time: {now.strftime('%Y-%m-%d %H:%M:%S')} (Hour: {now.hour})")
    
    # Features status
    logger.info("\n✨ FEATURES:")
    logger.info(f"   💰 Compounding: {'' if USE_COMPOUNDING else ''}" + 
                (f" (Risk: {RISK_PERCENT}%)" if USE_COMPOUNDING else ""))
    logger.info(f"   📉 De-leverage: {'' if USE_DELEVERAGE else ''}")
    logger.info(f"   🔄 Trailing Stop: {'' if USE_TRAILING_STOP else ''}" +
                (f" (Activate: {TRAILING_ACTIVATION_PIPS} pips, Distance: {TRAILING_DISTANCE_PIPS} pips)" if USE_TRAILING_STOP else ""))
    logger.info(f"   🌏 Asian Session: {ASIAN_SESSION_START}:00-{ASIAN_SESSION_END}:00 (XAUUSD scalping zone)")
    logger.info(f"   🚫 Blackout: {BLACKOUT_START}:00-{BLACKOUT_END}:00 (Spread protection)")
    logger.info(f"   📐 Grid: Spacing={GRID_SPACING_PIPS} pips, Levels={GRID_LEVELS_MIN}-{GRID_LEVELS_MAX} dynamic")
    logger.info("=" * 70)
    
    try:
        account_info = connect_mt5(logger)
        if account_info is not None:
            current_balance = account_info.balance
        
        # CLEAR ALL PENDING ORDERS ON STARTUP
        clear_all_pending_orders_on_startup()
        
        # Hiển thị thống kê tháng
        trade_logger = get_trade_logger()
        stats = trade_logger.get_monthly_stats()
        logger.info(f"📊 MONTHLY STATS: {stats['total_trades']} trades | Win Rate: {stats['win_rate']:.1f}% | P/L: ${stats['total_profit']:.2f}")
        logger.info(f"📁 Trade History: {trade_logger.log_file}")
        logger.info("=" * 70)
        
        last_candle_times_m1 = {}
        
        while True:
            try:
                # Check BLACKOUT period
                if is_blackout_period():
                    now = datetime.now()
                    logger.info(f"🚫 BLACKOUT ({now.strftime('%H:%M')}) - Bank session {BLACKOUT_START}:00-{BLACKOUT_END}:00")
                    logger.info(f"   Spread cao, nghỉ giao dịch. Next check in 5 phút...")
                    time.sleep(300)
                    continue
                
                # Process M1 Grid Trading for each symbol
                for symbol in symbols:
                    try:
                        # Calculate risk
                        risk_usd = calculate_risk_usd(symbol)
                        
                        # Process M1 Grid Trading
                        last_candle_times_m1 = process_m1_scalping(symbol, last_candle_times_m1, risk_usd)
                        
                        # Trailing Stop - kiểm tra mỗi loop để phản ứng nhanh
                        if USE_TRAILING_STOP:
                            manage_trailing_stop(symbol)
                            
                    except Exception as e:
                        logger.error(f"❌ [{symbol}] Error: {e}")
                        import traceback
                        logger.error(traceback.format_exc())
                
                # Update balance
                current_balance = get_account_balance()
                
                # Sleep M1 interval
                time.sleep(M1_CHECK_INTERVAL_SECONDS)
                
            except Exception as e:
                logger.error(f"❌ Error in main loop: {e}")
                time.sleep(M1_CHECK_INTERVAL_SECONDS)
                
    except KeyboardInterrupt:
        logger.info("\n⛔ Bot stopped by user")
    except Exception as e:
        logger.error(f"💥 Fatal error: {e}")
    finally:
        disconnect_mt5(logger)
        logger.info("👋 Bot shutdown complete")


if __name__ == "__main__":
    main()