# =============================================================================
# ADVANCED BACKTEST - Multi-Strategy Trading System
# Hỗ trợ: Compounding, Multi-Symbol, Session Filtering, Pyramiding
# =============================================================================

import MetaTrader5 as mt5
import pandas as pd
import pandas_ta as ta
from datetime import datetime, timedelta, timezone
from tabulate import tabulate

from config import (
    SYMBOL, TIMEFRAME,
    EMA_PERIOD, RSI_PERIOD, RSI_MIN, RSI_MAX,
    ADX_PERIOD, ADX_THRESHOLD,
    RR_RATIO, RISK_NORMAL, RISK_REDUCED, USE_DYNAMIC_RISK,
    # Advanced features
    USE_COMPOUNDING, RISK_PERCENT, INITIAL_BALANCE,
    USE_DELEVERAGE, DELEVERAGE_THRESHOLDS,
    USE_MULTI_SYMBOL, SYMBOLS_TO_TRADE,
    USE_SESSION_FILTER, PEAK_HOURS_START, PEAK_HOURS_END,
    PEAK_RISK_MULTIPLIER, OFF_PEAK_RISK_MULTIPLIER, SKIP_OFF_PEAK,
    USE_PYRAMIDING, MAX_PYRAMID_POSITIONS, PYRAMID_TRIGGER_RATIO, PYRAMID_LOT_RATIO,
    # Dynamic ADX
    USE_MTF_ADX, MTF_TIMEFRAMES, MTF_MIN_CONFIRMS,
    USE_ADAPTIVE_ADX, ADAPTIVE_ADX_LOOKBACK, ADAPTIVE_ADX_BASE, ADAPTIVE_ADX_VOLATILITY_MULT,
    USE_OPTIMIZED_ADX, OPTIMAL_ADX_FILE,
    # Dual-Bot M1 Scalping
    USE_DUAL_BOT, SIDEWAY_ADX_THRESHOLD, SIDEWAY_MIN_CANDLES, M1_RISK_MULTIPLIER,
    USE_ADAPTIVE_ADX_THRESHOLD, ADX_EMA_PERIOD, USE_ADX_SLOPE, ADX_SLOPE_PERIOD,
    ASIAN_SESSION_START, ASIAN_SESSION_END, USE_ASIAN_SESSION_FILTER,
    BLACKOUT_START, BLACKOUT_END, USE_BLACKOUT_FILTER,
    GRID_SPACING_PIPS, GRID_LEVELS, GRID_TP_PIPS, GRID_SL_PIPS, GRID_LOT_MULTIPLIER,
    USE_SPREAD_CHECK, GRID_MAX_SPREAD_PIPS, USE_EQUITY_STOP, EQUITY_STOP_PERCENT
)

# Import các hàm từ main.py để tái sử dụng
from main import connect_mt5, disconnect_mt5

# Import optimizer để load optimal ADX
try:
    from adx_optimizer import load_optimal_adx
except ImportError:
    def load_optimal_adx(symbol, session='all'):
        return None


# =============================================================================
# LẤY DỮ LIỆU LỊCH SỬ
# =============================================================================

def get_historical_data(symbol, days_back=180):
    """
    Lấy dữ liệu lịch sử từ MT5 cho một symbol cụ thể
    """
    end_time = datetime.now()
    start_time = end_time - timedelta(days=days_back)
    
    print(f"📊 [{symbol}] Fetching data from {start_time.strftime('%Y-%m-%d')} to {end_time.strftime('%Y-%m-%d')}")
    
    rates = mt5.copy_rates_range(symbol, TIMEFRAME, start_time, end_time)
    
    if rates is None or len(rates) == 0:
        print(f"⚠️ [{symbol}] No data available")
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df['symbol'] = symbol  # Thêm cột symbol
    
    print(f"✅ [{symbol}] Loaded {len(df)} candles")
    
    df['ema_200'] = ta.ema(df['close'], length=EMA_PERIOD)
    df['rsi'] = ta.rsi(df['close'], length=RSI_PERIOD)
    
    adx_data = ta.adx(df['high'], df['low'], df['close'], length=ADX_PERIOD)
    if adx_data is not None:
        df['adx'] = adx_data[f'ADX_{ADX_PERIOD}']
    else:
        df['adx'] = 25
    
    # Tính volatility cho Adaptive ADX
    df['volatility'] = df['high'] - df['low']  # True range simplified
    df['avg_volatility'] = df['volatility'].rolling(window=ADAPTIVE_ADX_LOOKBACK).mean()
    
    return df


def get_historical_data_m1(symbol, days_back=30):
    """
    Lấy dữ liệu M1 cho Dual-Bot backtest
    Fetch theo từng đợt 5000 nến và ghép lại để có đủ dữ liệu
    """
    import numpy as np
    
    CHUNK_SIZE = 5000  # MT5 thường giới hạn ~10000 bars per request
    all_chunks = []  # List of numpy arrays
    
    print(f"📊 [{symbol}] Fetching M1 data ({days_back} days) in chunks...")
    
    # Tính số nến M1 cần lấy (1 ngày = 1440 nến M1)
    total_bars_needed = days_back * 1440
    total_fetched = 0
    
    # Fetch theo chunks
    offset = 0
    max_attempts = 50  # Tối đa 50 lần request để lấy đủ 180 ngày
    
    for attempt in range(max_attempts):
        rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, offset, CHUNK_SIZE)
        
        if rates is None or len(rates) == 0:
            break
        
        all_chunks.append(rates)
        total_fetched += len(rates)
        print(f"   📦 Chunk {attempt + 1}: +{len(rates)} candles (total: {total_fetched})")
        
        offset += CHUNK_SIZE
        
        # Đã đủ số nến cần
        if total_fetched >= total_bars_needed:
            print(f"   ✅ Đã đủ {total_bars_needed} nến")
            break
        
        # Nếu chunk nhỏ hơn CHUNK_SIZE, đã hết dữ liệu
        if len(rates) < CHUNK_SIZE:
            print(f"   ⚠️ Hết dữ liệu M1 sau {total_fetched} nến")
            break
    
    if total_fetched < 100:
        print(f"⚠️ [{symbol}] Không đủ dữ liệu M1 ({total_fetched} nến < 100)")
        return None
    
    # Ghép tất cả chunks bằng numpy concatenate
    all_rates = np.concatenate(all_chunks)
    
    # Tạo DataFrame và sắp xếp theo thời gian
    df = pd.DataFrame(all_rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df['symbol'] = symbol
    df = df.sort_values('time').reset_index(drop=True)
    
    # Loại bỏ duplicates
    df = df.drop_duplicates(subset=['time'])
    
    print(f"✅ [{symbol}] Loaded {len(df)} M1 candles (từ {df['time'].min()} đến {df['time'].max()})")
    
    return df


# MT5 Timezone offset (Exness thường là UTC+0 hoặc UTC+2/+3)
# Điều chỉnh nếu broker dùng timezone khác
MT5_TIMEZONE_OFFSET = 0  # Exness MT5 thường dùng UTC+0
VN_TIMEZONE_OFFSET = 7   # Việt Nam = UTC+7

def get_vn_hour(candle_time):
    """
    Chuyển đổi giờ MT5 sang giờ Việt Nam
    MT5 time (UTC+0) → VN time (UTC+7)
    """
    # Công thức: VN_hour = MT5_hour - MT5_offset + VN_offset
    vn_hour = (candle_time.hour - MT5_TIMEZONE_OFFSET + VN_TIMEZONE_OFFSET) % 24
    return vn_hour


def is_blackout_period_backtest(candle_time):
    """
    Check if candle time is in Blackout period (04:00-06:00 VN)
    Bank session transition - Spread giãn rộng
    """
    if not USE_BLACKOUT_FILTER:
        return False
    
    vn_hour = get_vn_hour(candle_time)
    
    return BLACKOUT_START <= vn_hour < BLACKOUT_END


def is_asian_session_backtest(candle_time):
    """
    Check if candle time is in M1 Scalping session (06:00-14:00 VN)
    EURUSD sideway zone - "giờ ngủ đông"
    """
    if not USE_ASIAN_SESSION_FILTER:
        return True
    
    vn_hour = get_vn_hour(candle_time)
    
    if ASIAN_SESSION_START <= ASIAN_SESSION_END:
        return ASIAN_SESSION_START <= vn_hour < ASIAN_SESSION_END
    else:
        return vn_hour >= ASIAN_SESSION_START or vn_hour < ASIAN_SESSION_END


def check_sideways_backtest(df_m5, idx):
    """
    Kiểm tra M5 có đang sideway tại thời điểm idx không
    """
    if idx < SIDEWAY_MIN_CANDLES + ADX_PERIOD:
        return False
    
    # Lấy ADX trung bình của SIDEWAY_MIN_CANDLES nến gần nhất
    recent_adx = df_m5.iloc[idx - SIDEWAY_MIN_CANDLES:idx]['adx'].mean()
    
    if pd.isna(recent_adx):
        return False
    
    return recent_adx < SIDEWAY_ADX_THRESHOLD


# =============================================================================
# DYNAMIC ADX SYSTEM
# =============================================================================

# Timeframe mapping for MT5
TF_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}


def get_mtf_adx_data(symbol, candle_time):
    """
    Lấy ADX từ nhiều timeframe tại thời điểm cụ thể
    Returns: dict {timeframe: adx_value}
    """
    mtf_adx = {}
    
    for tf_name, weight in MTF_TIMEFRAMES:
        tf = TF_MAP.get(tf_name, TIMEFRAME)
        
        # Lấy 50 nến gần nhất từ timeframe đó
        rates = mt5.copy_rates_from(symbol, tf, candle_time, 50)
        
        if rates is not None and len(rates) > 20:
            df_tf = pd.DataFrame(rates)
            adx_data = ta.adx(df_tf['high'], df_tf['low'], df_tf['close'], length=ADX_PERIOD)
            if adx_data is not None:
                mtf_adx[tf_name] = {
                    'adx': adx_data[f'ADX_{ADX_PERIOD}'].iloc[-1],
                    'weight': weight
                }
    
    return mtf_adx


def check_mtf_adx_confirmation(symbol, candle_time, threshold):
    """
    Kiểm tra xem có đủ timeframes confirm ADX > threshold không
    Returns: (bool confirmed, int num_confirms, dict details)
    """
    if not USE_MTF_ADX:
        return True, 0, {}
    
    mtf_adx = get_mtf_adx_data(symbol, candle_time)
    
    confirms = 0
    weighted_sum = 0
    total_weight = 0
    
    for tf_name, data in mtf_adx.items():
        if data['adx'] >= threshold:
            confirms += 1
        weighted_sum += data['adx'] * data['weight']
        total_weight += data['weight']
    
    weighted_avg = weighted_sum / total_weight if total_weight > 0 else 0
    
    is_confirmed = confirms >= MTF_MIN_CONFIRMS
    
    return is_confirmed, confirms, {
        'mtf_adx': mtf_adx,
        'weighted_avg': weighted_avg,
        'confirms': confirms,
        'required': MTF_MIN_CONFIRMS
    }


def get_adaptive_adx_threshold(row):
    """
    Tính ADX threshold động dựa trên volatility hiện tại
    Công thức: threshold = base + (current_vol / avg_vol - 1) * base * mult
    """
    if not USE_ADAPTIVE_ADX:
        return ADAPTIVE_ADX_BASE
    
    if pd.isna(row['volatility']) or pd.isna(row['avg_volatility']) or row['avg_volatility'] == 0:
        return ADAPTIVE_ADX_BASE
    
    volatility_ratio = row['volatility'] / row['avg_volatility']
    adjustment = (volatility_ratio - 1) * ADAPTIVE_ADX_BASE * ADAPTIVE_ADX_VOLATILITY_MULT
    
    threshold = ADAPTIVE_ADX_BASE + adjustment
    
    # Clamp trong khoảng hợp lý
    threshold = max(15, min(35, threshold))
    
    return round(threshold, 1)


def get_dynamic_adx_threshold(symbol, row, session='all'):
    """
    Kết hợp tất cả các phương pháp để lấy ADX threshold tối ưu
    Priority: Optimizer > Adaptive > Config Default
    """
    # 1. Thử load từ Optimizer
    if USE_OPTIMIZED_ADX:
        optimal = load_optimal_adx(symbol, session)
        if optimal is not None:
            return optimal, 'OPTIMIZED'
    
    # 2. Dùng Adaptive threshold
    if USE_ADAPTIVE_ADX:
        adaptive = get_adaptive_adx_threshold(row)
        return adaptive, 'ADAPTIVE'
    
    # 3. Fallback to config
    return ADX_THRESHOLD, 'CONFIG'
# =============================================================================

def detect_bearish_engulfing(row, prev_row):
    """Kiểm tra mô hình Bearish Engulfing"""
    is_prev_bullish = prev_row['close'] > prev_row['open']
    is_curr_bearish = row['close'] < row['open']
    engulfing = (row['open'] >= prev_row['close']) and (row['close'] < prev_row['open'])
    return is_prev_bullish and is_curr_bearish and engulfing


def detect_bullish_engulfing(row, prev_row):
    """Kiểm tra mô hình Bullish Engulfing"""
    is_prev_bearish = prev_row['close'] < prev_row['open']
    is_curr_bullish = row['close'] > row['open']
    engulfing = (row['open'] <= prev_row['close']) and (row['close'] > prev_row['open'])
    return is_prev_bearish and is_curr_bullish and engulfing


# =============================================================================
# SESSION FILTERING - Kiểm tra giờ giao dịch
# =============================================================================

def is_peak_session(candle_time):
    """
    Kiểm tra xem thời gian có nằm trong phiên cao điểm không
    Giờ VN (UTC+7): London+NY overlap = 14:00 - 23:00
    """
    vn_hour = get_vn_hour(candle_time)
    
    if PEAK_HOURS_START <= PEAK_HOURS_END:
        return PEAK_HOURS_START <= vn_hour < PEAK_HOURS_END
    else:
        # Trường hợp qua nửa đêm
        return vn_hour >= PEAK_HOURS_START or vn_hour < PEAK_HOURS_END


def get_session_risk_multiplier(candle_time):
    """
    Trả về hệ số nhân risk dựa trên phiên giao dịch
    Trả về None nếu SKIP_OFF_PEAK và đang ở phiên thấp điểm
    """
    if not USE_SESSION_FILTER:
        return 1.0
    
    if is_peak_session(candle_time):
        return PEAK_RISK_MULTIPLIER
    else:
        # OFF-PEAK session
        if SKIP_OFF_PEAK:
            return None  # Signal to skip this trade
        return OFF_PEAK_RISK_MULTIPLIER


def get_deleverage_risk_percent(current_balance):
    """
    Trả về % risk dựa trên balance hiện tại (de-leveraging)
    """
    if not USE_DELEVERAGE:
        return RISK_PERCENT
    
    for threshold, risk_pct in DELEVERAGE_THRESHOLDS:
        if current_balance > threshold:
            return risk_pct
    
    return RISK_PERCENT  # Fallback


# =============================================================================
# COMPOUNDING - Tính risk dựa trên % số dư
# =============================================================================

def calculate_risk(current_balance, base_risk, candle_time):
    """
    Tính số tiền rủi ro dựa trên nhiều yếu tố:
    - Compounding với De-leveraging: % số dư giảm khi balance tăng
    - Session Filter: nhân hệ số theo phiên
    
    Returns: risk_usd hoặc None nếu nên skip trade
    """
    # Kiểm tra session trước
    session_multiplier = get_session_risk_multiplier(candle_time)
    if session_multiplier is None:
        return None  # Skip this trade (OFF-PEAK and SKIP_OFF_PEAK=True)
    
    if USE_COMPOUNDING:
        # Áp dụng de-leveraging
        risk_pct = get_deleverage_risk_percent(current_balance)
        risk = current_balance * (risk_pct / 100)
    else:
        risk = base_risk
    
    # Áp dụng session multiplier
    risk *= session_multiplier
    
    return round(risk, 2)


# =============================================================================
# SIMULATE TRADE - Mô phỏng giao dịch
# =============================================================================

def simulate_trade(df, entry_idx, trade_type, entry_price, sl_price, tp_price):
    """
    Mô phỏng một giao dịch để xem kết quả TP hay SL
    Trả về: exit_idx, exit_price, result, pnl_ratio
    """
    for i in range(entry_idx, len(df)):
        candle = df.iloc[i]
        bars_held = i - entry_idx + 1
        
        if trade_type == 'SELL':
            if candle['high'] >= sl_price:
                return {
                    'exit_idx': i,
                    'exit_price': sl_price,
                    'result': 'LOSS',
                    'pnl_ratio': -1.0,
                    'bars_held': bars_held
                }
            if candle['low'] <= tp_price:
                return {
                    'exit_idx': i,
                    'exit_price': tp_price,
                    'result': 'WIN',
                    'pnl_ratio': RR_RATIO,
                    'bars_held': bars_held
                }
        
        elif trade_type == 'BUY':
            if candle['low'] <= sl_price:
                return {
                    'exit_idx': i,
                    'exit_price': sl_price,
                    'result': 'LOSS',
                    'pnl_ratio': -1.0,
                    'bars_held': bars_held
                }
            if candle['high'] >= tp_price:
                return {
                    'exit_idx': i,
                    'exit_price': tp_price,
                    'result': 'WIN',
                    'pnl_ratio': RR_RATIO,
                    'bars_held': bars_held
                }
    
    # Trade vẫn đang mở
    last_price = df.iloc[-1]['close']
    if trade_type == 'SELL':
        pnl_ratio = (entry_price - last_price) / (sl_price - entry_price)
    else:
        pnl_ratio = (last_price - entry_price) / (entry_price - sl_price)
    
    return {
        'exit_idx': len(df) - 1,
        'exit_price': last_price,
        'result': 'OPEN',
        'pnl_ratio': round(pnl_ratio, 2),
        'bars_held': len(df) - entry_idx
    }


def check_pyramid_opportunity(df, idx, entry_price, tp_price, trade_type):
    """
    Kiểm tra xem giá đã đi được PYRAMID_TRIGGER_RATIO quãng đường chưa
    """
    current_price = df.iloc[idx]['close']
    
    if trade_type == 'BUY':
        target_distance = tp_price - entry_price
        current_progress = current_price - entry_price
    else:  # SELL
        target_distance = entry_price - tp_price
        current_progress = entry_price - current_price
    
    if target_distance <= 0:
        return False
    
    progress_ratio = current_progress / target_distance
    return progress_ratio >= PYRAMID_TRIGGER_RATIO


# =============================================================================
# M1 GRID TRADING BACKTEST (XAUUSD)
# =============================================================================

def backtest_grid_trading(symbol, df_m1, df_m5, initial_balance):
    """
    Backtest XAUUSD Grid Trading M1:
    - Mô phỏng pending orders (BUY LIMIT / SELL LIMIT)
    - Chỉ trade khi M5 Defense Mode
    - Chỉ trade trong Asian Session (06:00-14:00 VN)
    - Không trade trong Blackout (04:00-06:00 VN)
    """
    if df_m1 is None or df_m5 is None:
        return []
    
    trades = []
    current_balance = initial_balance
    
    print(f"\n🔍 [{symbol}] Running M1 Grid Trading Backtest...")
    
    # === Tính pip value cho XAUUSD ===
    # Giả định: 1 pip = 0.1 (10 points) cho XAUUSD
    pip_value = 0.1
    
    grid_spacing = GRID_SPACING_PIPS * pip_value  # Khoảng cách grid
    grid_tp = GRID_TP_PIPS * pip_value             # Take profit
    grid_sl = GRID_SL_PIPS * pip_value             # Stop loss
    
    # === Pre-compute Defense Mode cho M5 ===
    df_m5 = df_m5.copy()
    
    if USE_ADAPTIVE_ADX_THRESHOLD:
        df_m5['adx_ema'] = df_m5['adx'].ewm(span=ADX_EMA_PERIOD, adjust=False).mean()
        df_m5['is_below_adaptive'] = df_m5['adx'] < df_m5['adx_ema']
    else:
        df_m5['is_below_adaptive'] = df_m5['adx'] < SIDEWAY_ADX_THRESHOLD
    
    if USE_ADX_SLOPE:
        df_m5['adx_slope'] = df_m5['adx'].diff(periods=ADX_SLOPE_PERIOD)
        df_m5['is_slope_negative'] = df_m5['adx_slope'] < 0
    else:
        df_m5['is_slope_negative'] = False
    
    df_m5['is_defense_mode'] = df_m5['is_below_adaptive'] | df_m5['is_slope_negative']
    
    # === Merge M1 với M5 ===
    df_m1 = df_m1.copy()
    df_m1 = df_m1.sort_values('time')
    df_m5_subset = df_m5[['time', 'is_defense_mode']].sort_values('time')
    
    df_merged = pd.merge_asof(df_m1, df_m5_subset, on='time', direction='backward')
    
    # === Filter: Asian + Defense Mode + Not Blackout ===
    df_merged['vn_hour'] = (df_merged['time'].dt.hour + 7) % 24
    
    if ASIAN_SESSION_START <= ASIAN_SESSION_END:
        is_asian = (df_merged['vn_hour'] >= ASIAN_SESSION_START) & (df_merged['vn_hour'] < ASIAN_SESSION_END)
    else:
        is_asian = (df_merged['vn_hour'] >= ASIAN_SESSION_START) | (df_merged['vn_hour'] < ASIAN_SESSION_END)
    
    if USE_BLACKOUT_FILTER:
        is_not_blackout = ~((df_merged['vn_hour'] >= BLACKOUT_START) & (df_merged['vn_hour'] < BLACKOUT_END))
    else:
        is_not_blackout = True
    
    df_filtered = df_merged[
        is_asian & 
        is_not_blackout &
        (df_merged['is_defense_mode'] == True)
    ].copy()
    
    print(f"   📊 {len(df_m1)} M1 candles → {len(df_filtered)} qualified (Asian + Defense + !Blackout)")
    
    if len(df_filtered) == 0:
        return []
    
    # === Grid Trading Simulation ===
    # Mô phỏng đơn giản: Mỗi khi giá cross một grid level, mở lệnh và đóng tại TP/SL
    
    grid_center = None
    pending_buys = []   # List of {price, sl, tp}
    pending_sells = []
    
    for i in range(1, len(df_filtered)):
        row = df_filtered.iloc[i]
        prev_row = df_filtered.iloc[i-1]
        
        # === EQUITY PROTECT: Mô phỏng Equity Stop Loss ===
        if USE_EQUITY_STOP:
            drawdown_pct = (1 - (current_balance / initial_balance)) * 100
            if drawdown_pct >= EQUITY_STOP_PERCENT:
                print(f"   🚨 [{symbol}] Equity Stop Loss triggered in backtest ({drawdown_pct:.1f}%)")
                break
        
        current_price = row['close']
        prev_price = prev_row['close']
        high_price = row['high']
        low_price = row['low']
        
        # Reset grid mỗi phiên mới (khi giờ = ASIAN_SESSION_START)
        if row['vn_hour'] == ASIAN_SESSION_START and prev_row['vn_hour'] != ASIAN_SESSION_START:
            grid_center = current_price
            pending_buys = []
            pending_sells = []
            
            # Setup grid levels
            for level in range(1, GRID_LEVELS + 1):
                # BUY LIMIT dưới giá
                buy_price = grid_center - (grid_spacing * level)
                pending_buys.append({
                    'entry': buy_price,
                    'sl': buy_price - grid_sl,
                    'tp': buy_price + grid_tp
                })
                
                # SELL LIMIT trên giá
                sell_price = grid_center + (grid_spacing * level)
                pending_sells.append({
                    'entry': sell_price,
                    'sl': sell_price + grid_sl,
                    'tp': sell_price - grid_tp
                })
        
        if grid_center is None:
            continue
        
        # Kiểm tra BUY LIMIT được fill
        filled_buys = []
        for order in pending_buys:
            if low_price <= order['entry']:
                # Order filled
                risk_pct = get_deleverage_risk_percent(current_balance)
                risk_usd = current_balance * (risk_pct / 100) * M1_RISK_MULTIPLIER * GRID_LOT_MULTIPLIER
                
                # Kiểm tra TP/SL
                if high_price >= order['tp']:
                    result = 'WIN'
                    exit_price = order['tp']
                    pnl_ratio = (order['tp'] - order['entry']) / (order['entry'] - order['sl'])
                elif low_price <= order['sl']:
                    result = 'LOSS'
                    exit_price = order['sl']
                    pnl_ratio = -1.0
                else:
                    result = 'WIN'  # Assume TP hit trong ngày
                    exit_price = order['tp']
                    pnl_ratio = (order['tp'] - order['entry']) / (order['entry'] - order['sl'])
                
                pnl = pnl_ratio * risk_usd
                current_balance += pnl
                
                trades.append({
                    'time': row['time'],
                    'symbol': symbol,
                    'type': 'BUY_GRID',
                    'strategy': 'M1_GRID_TRADING',
                    'is_pyramid': False,
                    'entry': order['entry'],
                    'sl': order['sl'],
                    'tp': order['tp'],
                    'exit_price': exit_price,
                    'result': result,
                    'session': 'ASIAN',
                    'risk_usd': risk_usd,
                    'pnl_usd': pnl,
                    'balance': current_balance,
                    'bars_held': 1
                })
                
                filled_buys.append(order)
        
        for order in filled_buys:
            pending_buys.remove(order)
        
        # Kiểm tra SELL LIMIT được fill
        filled_sells = []
        for order in pending_sells:
            if high_price >= order['entry']:
                # Order filled
                risk_pct = get_deleverage_risk_percent(current_balance)
                risk_usd = current_balance * (risk_pct / 100) * M1_RISK_MULTIPLIER * GRID_LOT_MULTIPLIER
                
                # Kiểm tra TP/SL
                if low_price <= order['tp']:
                    result = 'WIN'
                    exit_price = order['tp']
                    pnl_ratio = (order['entry'] - order['tp']) / (order['sl'] - order['entry'])
                elif high_price >= order['sl']:
                    result = 'LOSS'
                    exit_price = order['sl']
                    pnl_ratio = -1.0
                else:
                    result = 'WIN'
                    exit_price = order['tp']
                    pnl_ratio = (order['entry'] - order['tp']) / (order['sl'] - order['entry'])
                
                pnl = pnl_ratio * risk_usd
                current_balance += pnl
                
                trades.append({
                    'time': row['time'],
                    'symbol': symbol,
                    'type': 'SELL_GRID',
                    'strategy': 'M1_GRID_TRADING',
                    'is_pyramid': False,
                    'entry': order['entry'],
                    'sl': order['sl'],
                    'tp': order['tp'],
                    'exit_price': exit_price,
                    'result': result,
                    'session': 'ASIAN',
                    'risk_usd': risk_usd,
                    'pnl_usd': pnl,
                    'balance': current_balance,
                    'bars_held': 1
                })
                
                filled_sells.append(order)
        
        for order in filled_sells:
            pending_sells.remove(order)
    
    print(f"✅ [{symbol}] M1 Grid Trading: {len(trades)} trades")
    return trades


# =============================================================================
# BACKTEST ENGINE - Multi-Symbol với tất cả tính năng nâng cao
# =============================================================================

def run_backtest(days_back=30):
    """
    CHƯƠNG TRÌNH BACKTEST HỢP NHẤT (UNIFIED CHRONOLOGICAL ENGINE)
    Mô phỏng tài khoản thực nơi Grid và Trend dùng chung một túi tiền.
    """
    symbol = SYMBOLS_TO_TRADE[0] if USE_MULTI_SYMBOL else SYMBOL
    
    # 1. Lấy dữ liệu
    df_m5 = get_historical_data(symbol, days_back)
    df_m1 = get_historical_data_m1(symbol, days_back)
    
    if df_m5 is None or df_m1 is None:
        print("❌ Không đủ dữ liệu để chạy backtest hợp nhất")
        return [], INITIAL_BALANCE

    print(f"\n🔄 Building Unified Timeline for {symbol}...")
    
    # Pre-compute các chỉ báo cho M5
    df_m5 = df_m5.copy()
    if USE_ADAPTIVE_ADX_THRESHOLD:
        df_m5['adx_ema'] = df_m5['adx'].ewm(span=ADX_EMA_PERIOD, adjust=False).mean()
        df_m5['is_defense_mode'] = (df_m5['adx'] < df_m5['adx_ema'])
    else:
        df_m5['is_defense_mode'] = (df_m5['adx'] < SIDEWAY_ADX_THRESHOLD)

    if USE_ADX_SLOPE:
        df_m5['adx_slope'] = df_m5['adx'].diff(periods=ADX_SLOPE_PERIOD)
        df_m5['is_defense_mode'] |= (df_m5['adx_slope'] < 0)

    # 2. Hợp nhất dữ liệu (Merge M5 signals into M1 timeline)
    df_m5_signals = df_m5[['time', 'open', 'high', 'low', 'close', 'ema_200', 'rsi', 'adx', 'is_defense_mode', 'volatility', 'avg_volatility']].copy()
    df_m1 = pd.merge_asof(df_m1.sort_values('time'), 
                          df_m5_signals.sort_values('time'), 
                          on='time', direction='backward', suffixes=('', '_m5'))

    # 3. Vòng lặp mô phỏng thời gian thực
    current_balance = INITIAL_BALANCE
    all_trades = []
    active_m5_trades = [] # List of open M5 positions
    grid_pending_buys = []
    grid_pending_sells = []
    grid_center = None
    last_trade_result = None
    
    print(f"🚀 Starting Chronological Simulation ({len(df_m1)} minutes)...")

    for i in range(1, len(df_m1)):
        row = df_m1.iloc[i]
        prev_row = df_m1.iloc[i-1]
        
        # --- A. KIỂM TRA ĐÓNG LỆNH M5 (Từng phút) ---
        still_active = []
        for pos in active_m5_trades:
            hit = False
            if pos['type'] == 'BUY':
                if row['low'] <= pos['sl']:
                    exit_price, result, pnl_ratio = pos['sl'], 'LOSS', -1.0
                    hit = True
                elif row['high'] >= pos['tp']:
                    exit_price, result, pnl_ratio = pos['tp'], 'WIN', RR_RATIO
                    hit = True
            else: # SELL
                # SELL: SL ở trên entry (giá tăng = thua), TP ở dưới entry (giá giảm = thắng)
                if row['high'] >= pos['sl']:
                    exit_price, result, pnl_ratio = pos['sl'], 'LOSS', -1.0
                    hit = True
                elif row['low'] <= pos['tp']:
                    exit_price, result, pnl_ratio = pos['tp'], 'WIN', RR_RATIO
                    hit = True

            if hit:
                pnl = pnl_ratio * pos['risk_usd']
                current_balance += pnl
                last_trade_result = result
                all_trades.append({**pos, 'exit_price': exit_price, 'result': result, 'pnl_usd': pnl, 'balance': current_balance, 'bars_held': (row['time'] - pos['time']).total_seconds()/60})
            else:
                still_active.append(pos)
        active_m5_trades = still_active

        # --- B. GRID TRADING LOGIC (XAUUSD) ---
        if USE_DUAL_BOT and "XAUUSD" in symbol.upper():
            vn_hour = get_vn_hour(row['time'])
            is_asian = ASIAN_SESSION_START <= vn_hour < ASIAN_SESSION_END
            is_not_blackout = not (BLACKOUT_START <= vn_hour < BLACKOUT_END) if USE_BLACKOUT_FILTER else True
            in_defense = row['is_defense_mode'] == True
            is_trending = row['adx'] >= ADX_THRESHOLD

            # Reset/Setup Grid khi vào phiên mới
            if is_asian and is_not_blackout and in_defense:
                prev_vn_hour = get_vn_hour(prev_row['time'])
                if grid_center is None or (vn_hour == ASIAN_SESSION_START and prev_vn_hour != ASIAN_SESSION_START):
                    grid_center = row['close']
                    grid_pending_buys = []
                    grid_pending_sells = []
                    pip = 0.1
                    for level in range(1, GRID_LEVELS + 1):
                        b_p = grid_center - (GRID_SPACING_PIPS * pip * level)
                        grid_pending_buys.append({'entry': b_p, 'sl': b_p - (GRID_SL_PIPS * pip), 'tp': b_p + (GRID_TP_PIPS * pip)})
                        s_p = grid_center + (GRID_SPACING_PIPS * pip * level)
                        grid_pending_sells.append({'entry': s_p, 'sl': s_p + (GRID_SL_PIPS * pip), 'tp': s_p - (GRID_TP_PIPS * pip)})
                
                # Check Fill Grid
                filled_buys = [o for o in grid_pending_buys if row['low'] <= o['entry']]
                for o in filled_buys:
                    # Tính Risk cho Grid
                    if USE_COMPOUNDING:
                        risk_m1_base = current_balance * (get_deleverage_risk_percent(current_balance) / 100)
                    else:
                        risk_m1_base = RISK_NORMAL
                    
                    risk_m1 = risk_m1_base * M1_RISK_MULTIPLIER * GRID_LOT_MULTIPLIER
                    
                    # Tìm điểm thoát thực tế (Look ahead M1)
                    exit_idx = -1
                    exit_price = 0
                    result = 'WIN'
                    pnl_ratio = (GRID_TP_PIPS / GRID_SL_PIPS)
                    
                    for j in range(i, len(df_m1)):
                        future_row = df_m1.iloc[j]
                        if future_row['low'] <= o['sl']:
                            exit_idx, exit_price, result, pnl_ratio = j, o['sl'], 'LOSS', -1.0
                            break
                        elif future_row['high'] >= o['tp']:
                            exit_idx, exit_price, result, pnl_ratio = j, o['tp'], 'WIN', (GRID_TP_PIPS / GRID_SL_PIPS)
                            break
                    
                    # Xử lý trường hợp không tìm được exit trong dữ liệu
                    if exit_idx == -1:
                        # Trade vẫn đang mở - tính theo giá cuối cùng
                        last_price = df_m1.iloc[-1]['close']
                        unrealized_pnl = (last_price - o['entry']) / (o['entry'] - o['sl'])
                        result = 'OPEN'
                        exit_price = last_price
                        pnl_ratio = unrealized_pnl
                    
                    pnl = pnl_ratio * risk_m1
                    current_balance += pnl
                    all_trades.append({
                        'time': row['time'], 'symbol': symbol, 'type': 'BUY_GRID', 
                        'strategy': 'M1_GRID_TRADING', 'entry': o['entry'], 
                        'exit_price': exit_price, 'result': result, 
                        'pnl_usd': pnl, 'balance': current_balance,
                        'risk_usd': risk_m1, 'session': 'ASIAN', 'is_pyramid': False,
                        'bars_held': (exit_idx - i) if exit_idx > 0 else len(df_m1) - i
                    })
                    grid_pending_buys.remove(o)

                filled_sells = [o for o in grid_pending_sells if row['high'] >= o['entry']]
                for o in filled_sells:
                    if USE_COMPOUNDING:
                        risk_m1_base = current_balance * (get_deleverage_risk_percent(current_balance) / 100)
                    else:
                        risk_m1_base = RISK_NORMAL
                    
                    risk_m1 = risk_m1_base * M1_RISK_MULTIPLIER * GRID_LOT_MULTIPLIER
                    
                    # Tìm điểm thoát thực tế (Look ahead M1)
                    exit_idx = -1
                    exit_price = 0
                    result = 'WIN'
                    pnl_ratio = (GRID_TP_PIPS / GRID_SL_PIPS)
                    
                    for j in range(i, len(df_m1)):
                        future_row = df_m1.iloc[j]
                        if future_row['high'] >= o['sl']:
                            exit_idx, exit_price, result, pnl_ratio = j, o['sl'], 'LOSS', -1.0
                            break
                        elif future_row['low'] <= o['tp']:
                            exit_idx, exit_price, result, pnl_ratio = j, o['tp'], 'WIN', (GRID_TP_PIPS / GRID_SL_PIPS)
                            break
                    
                    # Xử lý trường hợp không tìm được exit trong dữ liệu
                    if exit_idx == -1:
                        # Trade vẫn đang mở - tính theo giá cuối cùng
                        last_price = df_m1.iloc[-1]['close']
                        unrealized_pnl = (o['entry'] - last_price) / (o['sl'] - o['entry'])
                        result = 'OPEN'
                        exit_price = last_price
                        pnl_ratio = unrealized_pnl
                    
                    pnl = pnl_ratio * risk_m1
                    current_balance += pnl
                    all_trades.append({
                        'time': row['time'], 'symbol': symbol, 'type': 'SELL_GRID', 
                        'strategy': 'M1_GRID_TRADING', 'entry': o['entry'], 
                        'exit_price': exit_price, 'result': result, 
                        'pnl_usd': pnl, 'balance': current_balance,
                        'risk_usd': risk_m1, 'session': 'ASIAN', 'is_pyramid': False,
                        'bars_held': (exit_idx - i) if exit_idx > 0 else len(df_m1) - i
                    })
                    grid_pending_sells.remove(o)
            else:
                grid_center = None # Clear grid outside session

        # --- C. TREND FOLLOWING (M5 Signals) ---
        # Chỉ check khi kết thúc nến M5 (phút 0, 5, 10...)
        if i > 5 and row['time'].minute % 5 == 0: # Chỉ check thời gian, bỏ check is_trending ở đây
            # Lấy dữ liệu 2 nến M5 gần nhất để check Engulfing (Đảm bảo dùng nến M5 thật)
            # row['open_m5'] chính là giá mở của nến M5 hiện tại
            # Chúng ta cần detect dựa trên nến M5 VỪA ĐÓNG (nến i-1 của khung M5)
            
            # Tìm nến M5 vừa đóng trong df_m5
            m5_time = row['time']
            m5_row_idx = df_m5_signals[df_m5_signals['time'] == m5_time].index
            
            if len(m5_row_idx) > 0:
                idx = m5_row_idx[0]
                
                # FIX LOOK-AHEAD BIAS:
                # Tại thời điểm 10:05 (open), ta chỉ được nhìn nến 10:00 (vừa close) và 09:55
                # idx là dòng 10:05 (Future) -> Không được dùng cho Signal
                # idx-1 là dòng 10:00 (Just Closed) -> Signal Candle
                # idx-2 là dòng 09:55 (Previous) -> Setup Candle
                
                if idx >= 2:
                    m5_signal_candle = df_m5_signals.iloc[idx-1] # Nến vừa đóng (Confirmation)
                    m5_setup_candle = df_m5_signals.iloc[idx-2]  # Nến trước đó
                    
                    # Check Trend & Indicators trên nến vừa đóng
                    is_trending_m5 = m5_signal_candle['adx'] >= ADX_THRESHOLD
                    
                    if is_trending_m5: # Chỉ check tiếp nếu ADX confirm
                        is_buy = m5_signal_candle['close'] > m5_signal_candle['ema_200'] and detect_bullish_engulfing(m5_signal_candle, m5_setup_candle)
                        is_sell = m5_signal_candle['close'] < m5_signal_candle['ema_200'] and detect_bearish_engulfing(m5_signal_candle, m5_setup_candle)
                        
                        if (is_buy or is_sell) and len(active_m5_trades) == 0:
                            # Kiểm tra RSI (Dùng dữ liệu nến vừa đóng)
                            if RSI_MIN <= m5_signal_candle['rsi'] <= RSI_MAX:
                                risk_usd = calculate_risk(current_balance, RISK_NORMAL, row['time'])
                                if risk_usd:
                                    # Entry tại giá Open của nến TIẾP THEO (realistic entry)
                                    # Lấy nến M1 tiếp theo nếu có, nếu không dùng close hiện tại
                                    if i + 1 < len(df_m1):
                                        entry_p = df_m1.iloc[i + 1]['open']  # Giá open nến tiếp theo
                                    else:
                                        entry_p = row['close']  # Fallback
                                    
                                    if is_buy:
                                        sl_p = m5_signal_candle['low'] # SL dưới đáy nến tín hiệu
                                        sl_dist = entry_p - sl_p
                                        if sl_dist <= 0:  # Bảo vệ: entry thấp hơn SL
                                            continue
                                        tp_p = entry_p + (sl_dist * RR_RATIO)
                                    else:
                                        sl_p = m5_signal_candle['high'] # SL trên đỉnh nến tín hiệu
                                        sl_dist = sl_p - entry_p
                                        if sl_dist <= 0:  # Bảo vệ: entry cao hơn SL
                                            continue
                                        tp_p = entry_p - (sl_dist * RR_RATIO)
                                    
                                    active_m5_trades.append({
                                        'time': row['time'], 'symbol': symbol, 'type': 'BUY' if is_buy else 'SELL',
                                        'strategy': 'M5_TREND_FOLLOWING', 'entry': entry_p, 'sl': sl_p, 'tp': tp_p,
                                        'risk_usd': risk_usd, 'session': 'PEAK' if is_peak_session(row['time']) else 'OFF_PEAK',
                                        'is_pyramid': False
                                    })

    # Sắp xếp và trả về
    all_trades.sort(key=lambda x: x['time'])
    return all_trades, current_balance


# =============================================================================
# THỐNG KÊ KẾT QUẢ
# =============================================================================

def calculate_statistics(trades, final_balance):
    """Tính toán thống kê từ danh sách giao dịch"""
    if not trades:
        return None
    
    df_trades = pd.DataFrame(trades)
    closed_trades = df_trades[df_trades['result'] != 'OPEN']
    
    if len(closed_trades) == 0:
        return None
    
    total_trades = len(closed_trades)
    wins = len(closed_trades[closed_trades['result'] == 'WIN'])
    losses = len(closed_trades[closed_trades['result'] == 'LOSS'])
    win_rate = (wins / total_trades) * 100 if total_trades > 0 else 0
    
    total_pnl = closed_trades['pnl_usd'].sum()
    
    # Profit factor
    gross_profit = closed_trades[closed_trades['pnl_usd'] > 0]['pnl_usd'].sum()
    gross_loss = abs(closed_trades[closed_trades['pnl_usd'] < 0]['pnl_usd'].sum())
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
    
    # Max drawdown
    cumulative_pnl = closed_trades['pnl_usd'].cumsum()
    peak = cumulative_pnl.expanding().max()
    drawdown = cumulative_pnl - peak
    max_drawdown = drawdown.min()
    
    # Return on investment
    roi = ((final_balance - INITIAL_BALANCE) / INITIAL_BALANCE) * 100
    
    # Phân tích per-symbol
    symbol_stats = ""
    if USE_MULTI_SYMBOL:
        for symbol in closed_trades['symbol'].unique():
            sym_trades = closed_trades[closed_trades['symbol'] == symbol]
            sym_wins = len(sym_trades[sym_trades['result'] == 'WIN'])
            sym_pnl = sym_trades['pnl_usd'].sum()
            symbol_stats += f"\n      {symbol}: {len(sym_trades)} trades, {sym_wins} wins, ${sym_pnl:.2f}"
    
    # Phân tích per-session
    session_stats = ""
    if USE_SESSION_FILTER:
        for session in ['PEAK', 'OFF_PEAK']:
            sess_trades = closed_trades[closed_trades['session'] == session]
            if len(sess_trades) > 0:
                sess_wins = len(sess_trades[sess_trades['result'] == 'WIN'])
                sess_pnl = sess_trades['pnl_usd'].sum()
                session_stats += f"\n      {session}: {len(sess_trades)} trades, {sess_wins} wins, ${sess_pnl:.2f}"
    
    # Pyramiding stats
    pyramid_stats = ""
    if USE_PYRAMIDING:
        pyramid_trades = closed_trades[closed_trades['is_pyramid'] == True]
        if len(pyramid_trades) > 0:
            pyr_wins = len(pyramid_trades[pyramid_trades['result'] == 'WIN'])
            pyr_pnl = pyramid_trades['pnl_usd'].sum()
            pyramid_stats = f"{len(pyramid_trades)} pyramids, {pyr_wins} wins, ${pyr_pnl:.2f}"
    
    stats = {
        'Total Trades': total_trades,
        'Wins / Losses': f"{wins} / {losses}",
        'Win Rate': f"{win_rate:.1f}%",
        'Total PnL': f"${total_pnl:.2f}",
        'Final Balance': f"${final_balance:.2f}",
        'ROI': f"{roi:.1f}%",
        'Profit Factor': f"{profit_factor:.2f}",
        'Max Drawdown': f"${max_drawdown:.2f}",
    }
    
    if symbol_stats:
        stats['Per-Symbol'] = symbol_stats
    if session_stats:
        stats['Per-Session'] = session_stats
    if pyramid_stats:
        stats['Pyramiding'] = pyramid_stats
    
    # Phân tích per-strategy (Dual-Bot)
    strategy_stats = ""
    if USE_DUAL_BOT and 'strategy' in closed_trades.columns:
        for strategy in closed_trades['strategy'].unique():
            strat_trades = closed_trades[closed_trades['strategy'] == strategy]
            if len(strat_trades) > 0:
                strat_wins = len(strat_trades[strat_trades['result'] == 'WIN'])
                strat_pnl = strat_trades['pnl_usd'].sum()
                strat_winrate = (strat_wins / len(strat_trades)) * 100
                strategy_stats += f"\n      {strategy}: {len(strat_trades)} trades, {strat_winrate:.1f}% WR, ${strat_pnl:.2f}"
    
    if strategy_stats:
        stats['Per-Strategy'] = strategy_stats
    
    return stats, df_trades


def print_results(stats, df_trades):
    """In kết quả backtest"""
    print("\n" + "=" * 70)
    print("📊 ADVANCED BACKTEST RESULTS")
    print("=" * 70)
    
    print("\n📈 OVERALL STATISTICS:")
    print("-" * 50)
    for key, value in stats.items():
        print(f"   {key}: {value}")
    
    print("\n📋 TRADE HISTORY (Last 20 trades):")
    print("-" * 70)
    
    # Chọn columns để hiển thị
    display_cols = ['time', 'symbol', 'type', 'result', 'session', 'risk_usd', 'pnl_usd', 'balance']
    
    # Thêm cột strategy nếu có (Dual-Bot)
    if 'strategy' in df_trades.columns:
        display_cols.insert(3, 'strategy')
    
    if USE_PYRAMIDING:
        display_cols.insert(4 if 'strategy' in df_trades.columns else 3, 'is_pyramid')
    
    table_data = df_trades[display_cols].tail(20).copy()
    table_data['time'] = table_data['time'].dt.strftime('%m-%d %H:%M')
    table_data['risk_usd'] = table_data['risk_usd'].apply(lambda x: f"${x:.0f}")
    table_data['pnl_usd'] = table_data['pnl_usd'].apply(lambda x: f"${x:+.2f}")
    table_data['balance'] = table_data['balance'].apply(lambda x: f"${x:.0f}")
    
    # Format strategy column (shorten for display)
    if 'strategy' in table_data.columns:
        def format_strategy(x):
            if 'MEAN_REVERSION' in str(x):
                return 'M1_MR'
            elif 'GRID_TRADING' in str(x):
                return 'M1_GR'
            else:
                return 'M5_TF'
        table_data['strategy'] = table_data['strategy'].apply(format_strategy)
    
    if USE_PYRAMIDING:
        table_data['is_pyramid'] = table_data['is_pyramid'].apply(lambda x: 'PYR' if x else '')
    
    headers = ['Time', 'Symbol', 'Type', 'Result', 'Session', 'Risk', 'PnL', 'Balance']
    
    # Thêm header Strategy cho Dual-Bot
    if 'strategy' in df_trades.columns:
        headers.insert(3, 'Strategy')
    
    if USE_PYRAMIDING:
        headers.insert(4 if 'strategy' in df_trades.columns else 3, 'Pyr')
    
    print(tabulate(table_data.values.tolist(), headers=headers, tablefmt='simple'))
    
    # Equity Curve
    print("\n📉 EQUITY CURVE:")
    print("-" * 50)
    closed = df_trades[df_trades['result'] != 'OPEN']
    if len(closed) > 0:
        step = max(1, len(closed) // 10)
        balances = closed['balance'].tolist()
        for i in range(0, len(balances), step):
            growth = ((balances[i] - INITIAL_BALANCE) / INITIAL_BALANCE) * 100
            bar_len = int(growth / 5) if growth > 0 else 0
            bar = "█" * min(bar_len, 40)
            print(f"   Trade {i+1:3d}: ${balances[i]:8.0f} ({growth:+.1f}%) {bar}")
        if len(balances) - 1 not in range(0, len(balances), step):
            growth = ((balances[-1] - INITIAL_BALANCE) / INITIAL_BALANCE) * 100
            print(f"   Trade {len(balances):3d}: ${balances[-1]:8.0f} ({growth:+.1f}%) [FINAL]")
    
    # Dual-Bot Strategy Breakdown
    if USE_DUAL_BOT and 'strategy' in df_trades.columns:
        print("\n🤖 DUAL-BOT STRATEGY BREAKDOWN:")
        print("-" * 50)
        
        for strategy in df_trades['strategy'].unique():
            if pd.isna(strategy):
                continue
            strat_trades = closed[closed['strategy'] == strategy]
            if len(strat_trades) > 0:
                strat_wins = len(strat_trades[strat_trades['result'] == 'WIN'])
                strat_losses = len(strat_trades[strat_trades['result'] == 'LOSS'])
                strat_pnl = strat_trades['pnl_usd'].sum()
                strat_winrate = (strat_wins / len(strat_trades)) * 100
                strat_avg_pnl = strat_pnl / len(strat_trades)
                
                # Shorten strategy name for display
                if "MEAN_REVERSION" in str(strategy):
                    display_name = "M1 Mean Reversion (EURUSD)"
                elif "GRID_TRADING" in str(strategy):
                    display_name = "M1 Grid Trading (XAUUSD)"
                else:
                    display_name = "M5 Trend Following"
                
                print(f"\n   📌 {display_name}:")
                print(f"      Trades: {len(strat_trades)} ({strat_wins}W / {strat_losses}L)")
                print(f"      Win Rate: {strat_winrate:.1f}%")
                print(f"      Total PnL: ${strat_pnl:+.2f}")
                print(f"      Avg PnL/Trade: ${strat_avg_pnl:+.2f}")


# =============================================================================
# MAIN
# =============================================================================

def main():
    print("=" * 70)
    print("🚀 ADVANCED XAUUSD ENGULFING STRATEGY BACKTEST")
    print("=" * 70)
    
    # Basic settings
    print(f"📊 Timeframe: M5 | EMA: {EMA_PERIOD} | RSI: {RSI_PERIOD} ({RSI_MIN}-{RSI_MAX})")
    print(f"📊 ADX Threshold: {ADX_THRESHOLD} | R:R = 1:{RR_RATIO}")
    
    # Advanced features status
    print("\n🔧 ADVANCED FEATURES:")
    
    # 1. Compounding + De-leveraging
    compounding_info = ""
    if USE_COMPOUNDING:
        compounding_info = f" ({RISK_PERCENT}% of balance)"
        if USE_DELEVERAGE:
            compounding_info += f"\n      De-leverage: "
            for threshold, pct in DELEVERAGE_THRESHOLDS[:2]:  # Show top 2 thresholds
                compounding_info += f">{threshold}→{pct}%, "
            compounding_info = compounding_info.rstrip(", ")
    print(f"   1. Compounding: {'✅ ON' if USE_COMPOUNDING else '❌ OFF'}" + compounding_info)
    
    # 2. Multi-Symbol
    print(f"   2. Multi-Symbol: {'✅ ON' if USE_MULTI_SYMBOL else '❌ OFF'}" +
          (f" ({', '.join(SYMBOLS_TO_TRADE)})" if USE_MULTI_SYMBOL else ""))
    
    # 3. Session Filter + OFF-PEAK
    session_info = ""
    if USE_SESSION_FILTER:
        session_info = f" (Peak: {PEAK_HOURS_START}:00-{PEAK_HOURS_END}:00 VN)"
        if SKIP_OFF_PEAK:
            session_info += "\n      OFF-PEAK: ⛔ SKIP TRADING"
        else:
            session_info += f"\n      OFF-PEAK: Risk x{OFF_PEAK_RISK_MULTIPLIER}"
    print(f"   3. Session Filter: {'✅ ON' if USE_SESSION_FILTER else '❌ OFF'}" + session_info)
    
    # 4. Pyramiding
    print(f"   4. Pyramiding: {'✅ ON' if USE_PYRAMIDING else '❌ OFF'}" +
          (f" (Max {MAX_PYRAMID_POSITIONS} pos, trigger at {int(PYRAMID_TRIGGER_RATIO*100)}%)" if USE_PYRAMIDING else ""))
    
    # 5. Dynamic ADX
    adx_info = ""
    if USE_OPTIMIZED_ADX or USE_ADAPTIVE_ADX or USE_MTF_ADX:
        adx_info = " (Active modes: "
        modes = []
        if USE_OPTIMIZED_ADX:
            modes.append("Optimizer")
        if USE_ADAPTIVE_ADX:
            modes.append("Adaptive")
        if USE_MTF_ADX:
            modes.append(f"MTF:{','.join([tf for tf, _ in MTF_TIMEFRAMES])}")
        adx_info += ", ".join(modes) + ")"
    print(f"   5. Dynamic ADX: {'✅ ON' if (USE_OPTIMIZED_ADX or USE_ADAPTIVE_ADX or USE_MTF_ADX) else '❌ OFF'}" + adx_info)
    
    print(f"\n💰 Initial Balance: ${INITIAL_BALANCE}")
    print("=" * 70)
    
    try:
        connect_mt5()
        
        trades, final_balance = run_backtest(days_back=60)
        if not trades:
            print("\n⚠️ No trades found in the backtest period!")
            return
        
        result = calculate_statistics(trades, final_balance)
        if result:
            stats, df_trades = result
            print_results(stats, df_trades)
        
        # Save to CSV
        df_trades = pd.DataFrame(trades)
        csv_filename = f"backtest_advanced_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        df_trades.to_csv(csv_filename, index=False)
        print(f"\n💾 Results saved to: {csv_filename}")
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        disconnect_mt5()


if __name__ == "__main__":
    main()
