# =============================================================================
# ADX OPTIMIZER BOT
# Chạy song song liên tục để tìm ADX threshold tối ưu cho từng symbol/session
# Tự động cập nhật optimal_adx.json theo chu kỳ
# =============================================================================

import MetaTrader5 as mt5
import pandas as pd
import pandas_ta as ta
import json
import time
import logging
from datetime import datetime, timedelta

from config import (
    SYMBOL, TIMEFRAME,
    EMA_PERIOD, RSI_PERIOD, RSI_MIN, RSI_MAX,
    RR_RATIO,
    SYMBOLS_TO_TRADE, USE_MULTI_SYMBOL,
    OPTIMIZER_LOOKBACK_DAYS, OPTIMIZER_ADX_RANGE, OPTIMIZER_ADX_STEP,
    OPTIMAL_ADX_FILE
)

from mt5_connection import connect_mt5, disconnect_mt5
from candlestick_patterns import detect_bearish_engulfing, detect_bullish_engulfing
from session_utils import is_peak_session

# Cấu hình optimizer daemon
OPTIMIZER_INTERVAL_MINUTES = 60  # Tối ưu lại mỗi 60 phút
OPTIMIZER_RUN_CONTINUOUS = True  # True = chạy liên tục, False = chạy 1 lần

# Cấu hình logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('adx_optimizer.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_historical_data(symbol, days_back=30):
    """Lấy dữ liệu lịch sử từ MT5"""
    end_time = datetime.now()
    start_time = end_time - timedelta(days=days_back)
    
    rates = mt5.copy_rates_range(symbol, TIMEFRAME, start_time, end_time)
    
    if rates is None or len(rates) == 0:
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df['symbol'] = symbol
    
    # Tính các chỉ báo
    df['ema_200'] = ta.ema(df['close'], length=EMA_PERIOD)
    df['rsi'] = ta.rsi(df['close'], length=RSI_PERIOD)
    
    return df


def calculate_adx_for_df(df, adx_period=14):
    """Tính ADX cho DataFrame"""
    adx_data = ta.adx(df['high'], df['low'], df['close'], length=adx_period)
    if adx_data is not None:
        df['adx'] = adx_data[f'ADX_{adx_period}']
    else:
        df['adx'] = 25
    return df


# =============================================================================
# QUICK BACKTEST - Simplified for optimization
# =============================================================================

def quick_backtest(df, adx_threshold, session_filter=None):
    """
    Chạy backtest nhanh với ADX threshold cụ thể
    session_filter: None = all, 'PEAK', 'OFF_PEAK'
    
    Returns: dict với wins, losses, total_trades, win_rate, profit_factor
    """
    wins = 0
    losses = 0
    
    start_idx = max(EMA_PERIOD, 14, RSI_PERIOD) + 5
    
    for i in range(start_idx, len(df) - 10):  # -10 để có đủ nến check TP/SL
        row = df.iloc[i]
        prev_row = df.iloc[i-1]
        next_row = df.iloc[i+1]
        
        # Skip nếu không có dữ liệu
        if pd.isna(row['ema_200']) or pd.isna(row['rsi']) or pd.isna(row['adx']):
            continue
        
        # Session filter
        if session_filter:
            is_peak = is_peak_session(row['time'])
            if session_filter == 'PEAK' and not is_peak:
                continue
            if session_filter == 'OFF_PEAK' and is_peak:
                continue
        
        # Điều kiện chung
        is_trending = row['adx'] >= adx_threshold
        rsi_in_range = RSI_MIN <= row['rsi'] <= RSI_MAX
        
        if not is_trending or not rsi_in_range:
            continue
        
        # Check signals
        signal = None
        if row['close'] < row['ema_200'] and detect_bearish_engulfing(row, prev_row):
            signal = 'SELL'
            entry_price = next_row['open']
            sl_price = row['high']
            sl_distance = sl_price - entry_price
            tp_price = entry_price - (sl_distance * RR_RATIO)
        elif row['close'] > row['ema_200'] and detect_bullish_engulfing(row, prev_row):
            signal = 'BUY'
            entry_price = next_row['open']
            sl_price = row['low']
            sl_distance = entry_price - sl_price
            tp_price = entry_price + (sl_distance * RR_RATIO)
        
        if signal is None:
            continue
        
        # Quick simulate - check next 50 candles
        for j in range(i+1, min(i+51, len(df))):
            candle = df.iloc[j]
            
            if signal == 'SELL':
                if candle['high'] >= sl_price:
                    losses += 1
                    break
                if candle['low'] <= tp_price:
                    wins += 1
                    break
            else:  # BUY
                if candle['low'] <= sl_price:
                    losses += 1
                    break
                if candle['high'] >= tp_price:
                    wins += 1
                    break
    
    total = wins + losses
    win_rate = (wins / total * 100) if total > 0 else 0
    
    # Profit factor = (wins * RR) / losses
    profit_factor = (wins * RR_RATIO) / losses if losses > 0 else float('inf')
    
    return {
        'wins': wins,
        'losses': losses,
        'total': total,
        'win_rate': win_rate,
        'profit_factor': profit_factor,
        'expected_value': (win_rate/100 * RR_RATIO) - ((100-win_rate)/100)  # EV per trade
    }


# =============================================================================
# OPTIMIZER - Find optimal ADX threshold
# =============================================================================

def optimize_adx_for_symbol(symbol, days_back=30):
    """
    Tìm ADX threshold tối ưu cho một symbol
    Returns: dict với optimal thresholds cho PEAK và OFF_PEAK sessions
    """
    print(f"\n🔍 Optimizing ADX for {symbol}...")
    
    df = get_historical_data(symbol, days_back)
    if df is None:
        print(f"⚠️ No data for {symbol}")
        return None
    
    df = calculate_adx_for_df(df)
    print(f"   Loaded {len(df)} candles")
    
    adx_min, adx_max = OPTIMIZER_ADX_RANGE
    results = []
    
    # Test các ADX threshold khác nhau
    for adx_threshold in range(adx_min, adx_max + 1, OPTIMIZER_ADX_STEP):
        # Test ALL sessions
        all_result = quick_backtest(df, adx_threshold, None)
        
        # Test PEAK only
        peak_result = quick_backtest(df, adx_threshold, 'PEAK')
        
        # Test OFF_PEAK only
        off_peak_result = quick_backtest(df, adx_threshold, 'OFF_PEAK')
        
        results.append({
            'adx': adx_threshold,
            'all': all_result,
            'peak': peak_result,
            'off_peak': off_peak_result
        })
    
    # Tìm optimal cho mỗi session
    best_all = max(results, key=lambda x: x['all']['expected_value'] if x['all']['total'] >= 5 else -999)
    best_peak = max(results, key=lambda x: x['peak']['expected_value'] if x['peak']['total'] >= 3 else -999)
    best_off_peak = max(results, key=lambda x: x['off_peak']['expected_value'] if x['off_peak']['total'] >= 3 else -999)
    
    optimal = {
        'symbol': symbol,
        'all': {
            'adx_threshold': best_all['adx'],
            'win_rate': best_all['all']['win_rate'],
            'trades': best_all['all']['total'],
            'profit_factor': best_all['all']['profit_factor'],
            'expected_value': best_all['all']['expected_value']
        },
        'peak': {
            'adx_threshold': best_peak['adx'],
            'win_rate': best_peak['peak']['win_rate'],
            'trades': best_peak['peak']['total'],
            'profit_factor': best_peak['peak']['profit_factor'],
            'expected_value': best_peak['peak']['expected_value']
        },
        'off_peak': {
            'adx_threshold': best_off_peak['adx'],
            'win_rate': best_off_peak['off_peak']['win_rate'],
            'trades': best_off_peak['off_peak']['total'],
            'profit_factor': best_off_peak['off_peak']['profit_factor'],
            'expected_value': best_off_peak['off_peak']['expected_value']
        }
    }
    
    return optimal, results


def save_optimal_results(all_results):
    """Lưu kết quả tối ưu ra file JSON"""
    output = {
        'generated_at': datetime.now().isoformat(),
        'lookback_days': OPTIMIZER_LOOKBACK_DAYS,
        'adx_range': OPTIMIZER_ADX_RANGE,
        'symbols': {}
    }
    
    for symbol, optimal in all_results.items():
        output['symbols'][symbol] = {
            'all_sessions': optimal['all'],
            'peak': optimal['peak'],
            'off_peak': optimal['off_peak']
        }
    
    with open(OPTIMAL_ADX_FILE, 'w') as f:
        json.dump(output, f, indent=2)
    
    print(f"\n💾 Results saved to: {OPTIMAL_ADX_FILE}")


def load_optimal_adx(symbol, session='all'):
    """
    Load ADX threshold tối ưu từ file
    Dùng trong backtest/main bot
    """
    try:
        with open(OPTIMAL_ADX_FILE, 'r') as f:
            data = json.load(f)
        
        if symbol in data['symbols']:
            session_key = 'all_sessions' if session == 'all' else session
            return data['symbols'][symbol][session_key]['adx_threshold']
    except:
        pass
    
    return None  # Fallback to config ADX_THRESHOLD


# =============================================================================
# MAIN
# =============================================================================

def run_optimization_cycle():
    """Chạy một chu kỳ tối ưu hóa"""
    logger.info("-" * 60)
    logger.info("🔄 Starting optimization cycle...")
    logger.info(f"📊 Lookback: {OPTIMIZER_LOOKBACK_DAYS} days | ADX Range: {OPTIMIZER_ADX_RANGE}")
    
    # Xác định symbols cần optimize
    if USE_MULTI_SYMBOL:
        symbols = SYMBOLS_TO_TRADE
    else:
        symbols = [SYMBOL]
    
    all_results = {}
    
    for symbol in symbols:
        try:
            result = optimize_adx_for_symbol(symbol, OPTIMIZER_LOOKBACK_DAYS)
            if result:
                optimal, details = result
                all_results[symbol] = optimal
                
                # Log kết quả
                logger.info(f"   {symbol}: PEAK={optimal['peak']['adx_threshold']}, " +
                           f"OFF_PEAK={optimal['off_peak']['adx_threshold']}, " +
                           f"ALL={optimal['all']['adx_threshold']}")
        except Exception as e:
            logger.error(f"   Error optimizing {symbol}: {e}")
    
    # Lưu kết quả
    if all_results:
        save_optimal_results(all_results)
        logger.info(f"✅ Optimization complete. Updated {len(all_results)} symbols.")
    else:
        logger.warning("⚠️ No optimization results to save.")
    
    return all_results


def main():
    """
    Entry point cho ADX Optimizer Bot
    Chạy liên tục nếu OPTIMIZER_RUN_CONTINUOUS = True
    """
    logger.info("=" * 60)
    logger.info("🤖 ADX OPTIMIZER BOT STARTED")
    logger.info("=" * 60)
    logger.info(f"📊 Mode: {'CONTINUOUS' if OPTIMIZER_RUN_CONTINUOUS else 'SINGLE RUN'}")
    logger.info(f"📊 Interval: {OPTIMIZER_INTERVAL_MINUTES} minutes")
    logger.info(f"📊 Symbols: {SYMBOLS_TO_TRADE if USE_MULTI_SYMBOL else [SYMBOL]}")
    logger.info("=" * 60)
    
    try:
        connect_mt5()
        
        if OPTIMIZER_RUN_CONTINUOUS:
            # Chạy liên tục
            logger.info("🔁 Running in CONTINUOUS mode (Press Ctrl+C to stop)")
            
            while True:
                try:
                    # Chạy một chu kỳ tối ưu
                    run_optimization_cycle()
                    
                    # Đợi đến chu kỳ tiếp theo
                    next_run = datetime.now() + timedelta(minutes=OPTIMIZER_INTERVAL_MINUTES)
                    logger.info(f"⏰ Next optimization at: {next_run.strftime('%H:%M:%S')}")
                    logger.info(f"💤 Sleeping for {OPTIMIZER_INTERVAL_MINUTES} minutes...")
                    
                    time.sleep(OPTIMIZER_INTERVAL_MINUTES * 60)
                    
                except Exception as e:
                    logger.error(f"❌ Error in optimization cycle: {e}")
                    logger.info("🔄 Retrying in 5 minutes...")
                    time.sleep(300)  # Wait 5 minutes before retry
        else:
            # Chạy 1 lần
            result = run_optimization_cycle()
            
            if result:
                # Print detailed summary
                print("\n" + "=" * 60)
                print("📋 SUMMARY - RECOMMENDED ADX THRESHOLDS")
                print("=" * 60)
                for symbol, opt in result.items():
                    print(f"   {symbol}: PEAK={opt['peak']['adx_threshold']}, " +
                          f"OFF_PEAK={opt['off_peak']['adx_threshold']}, " +
                          f"ALL={opt['all']['adx_threshold']}")
                    
    except KeyboardInterrupt:
        logger.info("\n⛔ Optimizer stopped by user")
    except Exception as e:
        logger.error(f"❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        disconnect_mt5()
        logger.info("👋 ADX Optimizer shutdown complete")


if __name__ == "__main__":
    main()
