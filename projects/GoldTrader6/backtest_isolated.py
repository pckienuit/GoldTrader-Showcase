"""
Isolated backtest module for GoldTrader6.

This module runs a single backtest with specific feature flags.
It's called by backtest_runner.py with environment variables set before import.
"""

from __future__ import annotations

import config as config_module
from datetime import datetime
from typing import List

import numpy as np
import pandas as pd


def run_backtest_isolated(feature_name: str) -> dict:
    """Run a backtest with current feature settings and return metrics."""
    # Access config values directly from the module
    from config import (
        ACCOUNT_BALANCE, ADX_MAX, ADX_MIN, ALLOWED_REGIMES,
        ANFIS_PROXY_BSWAN_RATIO, ANFIS_PROXY_CALM_RATIO,
        ANFIS_PROXY_SHOCK_RATIO, COMPUTE_GARCH, CONSENSUS_THRESHOLD,
        CSV_PATH, EMA_FILTER, GARCH_WINDOW, LOT_MAX, LOT_MIN,
        MAX_HOLD_BARS, MAX_OPEN_ORDERS, NEAR_FILL_ATR_MULT,
        NEAR_FILL_ENABLED, NEAR_FILL_MAX_AGE_CANDLES, ORDER_MAX_AGE_BARS,
        PIP_SIZE, PIP_VALUE_PER_LOT, PROFIT_LOCK_MULTIPLIER,
        PROFIT_LOCK_RISK_PERCENT, PROFIT_LOCK_STOP_PERCENT,
        RISK_CALM_PCT, RISK_NORMAL_PCT, RISK_SHOCK_PCT,
        SL_MAX_PIPS, SL_MIN_PIPS, SL_MULTIPLIER_SCALE,
        TF_BE_ATR_MULT, TF_BE_LOCK_ATR_MULT, TF_S1_ACT_ATR_MULT,
        TF_S1_TRAIL_ATR_MULT, TF_S2_ACT_ATR_MULT, TF_S2_TRAIL_ATR_MULT,
        TIMEZONE_OFFSET, TP_RR, TRAILING_FACTOR, TRAILING_LOT_ENABLED,
        TRAILING_LOT_MULTIPLIER, USE_MIDLINE_TP, WARMUP_BARS,
        WIN_STREAK_FOR_TRAIL,
        SESSION_TUNING_ENABLED,
    )
    
    from data_module import get_data
    from execution_module import (
        CircuitBreaker, NearFillState, Order,
        ProfitLockManager, SessionTuner, TrailingLotState,
        cancel_order, calculate_limit_price, check_circuit_breaker,
        check_exit, check_fill, check_near_fill_orders,
        expire_old_orders, place_limit_order, update_atr_trailing_stop,
        update_trailing_sl,
    )
    from fuzzy_module import build_fuzzy_system, classify_signal, compute_fuzzy_signal
    from indicator_module import calculate_all
    from anfis_risk_module import SL_MULTIPLIERS, calculate_lot_size, detect_regime
    
    # Feature flags from config
    use_atr_trailing = TF_BE_ATR_MULT > 0  # Feature is active if multiplier > 0
    use_trailing_lot = TRAILING_LOT_ENABLED
    use_near_fill = NEAR_FILL_ENABLED
    use_session_tuning = SESSION_TUNING_ENABLED
    use_profit_lock = config_module.PROFIT_LOCK_ENABLED
    
    def _regime_from_row(row, garch_hist):
        if COMPUTE_GARCH and not pd.isna(row.get("garch_forecast", np.nan)):
            return detect_regime(row["garch_forecast"], garch_hist)
        atr_14 = row.get("atr_14", np.nan)
        atr_50 = row.get("atr_50", np.nan)
        if not pd.isna(atr_14) and not pd.isna(atr_50) and atr_50 > 0:
            ratio = atr_14 / atr_50
            if ratio >= ANFIS_PROXY_BSWAN_RATIO:
                return "black_swan"
            if ratio >= ANFIS_PROXY_SHOCK_RATIO:
                return "shock"
            if ratio <= ANFIS_PROXY_CALM_RATIO:
                return "calm"
        return "normal"
    
    def _pnl_at_price(order, price):
        if order.fill_price is None:
            return 0.0
        if order.order_type == "BUY_LIMIT":
            return round((price - order.fill_price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
        return round((order.fill_price - price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
    
    # Initialize
    sim = build_fuzzy_system()
    orders: List[Order] = []
    cb = CircuitBreaker()
    balance = float(ACCOUNT_BALANCE)
    equity_curve = [balance]
    trades = []
    
    # Counters
    atr_activations = 0
    trailing_lot_increases = 0
    near_fill_cancels = 0
    session_adjs = 0
    
    # Feature states
    trailing_lot_state = TrailingLotState() if use_trailing_lot else None
    session_tuner = SessionTuner() if use_session_tuning else None
    near_fill_state = NearFillState() if use_near_fill else None
    profit_lock = ProfitLockManager() if use_profit_lock else None
    
    if profit_lock:
        profit_lock.initial_balance = ACCOUNT_BALANCE
        profit_lock.peak_balance = ACCOUNT_BALANCE
    
    # Load data
    df = get_data(path=CSV_PATH, mode="csv")
    df = calculate_all(df, compute_garch=COMPUTE_GARCH, garch_window=GARCH_WINDOW)
    garch_history = df["garch_forecast"] if "garch_forecast" in df.columns else pd.Series(dtype=float)
    
    for i, (_, row) in enumerate(df.iterrows()):
        if i < WARMUP_BARS:
            continue
        
        ts = row.name
        now = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else datetime.now()
        close = float(row["close"])
        high = float(row["high"])
        low = float(row["low"])
        
        regime = _regime_from_row(row, garch_history)
        expire_old_orders(orders, i)
        
        # Near-fill check
        if use_near_fill and near_fill_state:
            atr_val = float(row.get("atr_14", 0.0))
            atr_pips = atr_val / PIP_SIZE if PIP_SIZE > 0 else 0.0
            cancelled = check_near_fill_orders(orders, close, atr_pips, i, near_fill_state)
            near_fill_cancels += len(cancelled)
        
        # Process orders
        newly_closed: List[Order] = []
        for order in orders:
            if order.status == "PENDING":
                check_fill(order, high, low, i)
            
            if order.status == "FILLED":
                atr14_pips = float(row.get("atr_14", 0.0)) / PIP_SIZE if PIP_SIZE > 0 else 0.0
                adx_val = float(row.get("adx", 25.0))
                
                if TRAILING_FACTOR > 0:
                    tf = 0.6 if regime == "shock" else TRAILING_FACTOR
                    update_trailing_sl(order, close, dynamic_sl_pips=atr14_pips, trailing_factor=tf)
                
                if use_atr_trailing and atr14_pips > 0:
                    prev_sl = order.current_sl
                    atr_state = update_atr_trailing_stop(
                        order, atr14_pips, close,
                        state=order.atr_trailing,
                        regime=regime,
                        adx_value=adx_val
                    )
                    if atr_state and atr_state.best_sl != prev_sl:
                        order.atr_trailing = atr_state
                        atr_activations += 1
                
                if check_exit(order, high, low):
                    newly_closed.append(order)
                elif order.fill_bar and i - order.fill_bar >= MAX_HOLD_BARS:
                    order.pnl = _pnl_at_price(order, close)
                    order.status = "CLOSED"
                    newly_closed.append(order)
        
        # Close orders
        for order in newly_closed:
            balance += order.pnl
            equity_curve.append(balance)
            trades.append({"type": order.order_type, "pnl": order.pnl, "status": order.status})
            if order.pnl < 0:
                cb.record_loss(now)
                if trailing_lot_state:
                    trailing_lot_state.record_loss()
            else:
                cb.record_win()
                if trailing_lot_state:
                    trailing_lot_state.record_win()
        
        # Black swan
        if regime == "black_swan":
            for order in orders:
                cancel_order(order, reason="black_swan")
            continue
        
        if check_circuit_breaker(cb, regime, now):
            continue
        
        if use_profit_lock and profit_lock and profit_lock.stop_triggered:
            continue
        
        if regime not in ALLOWED_REGIMES:
            continue
        
        # Check indicators
        req_cols = ["rsi", "stoch_k", "bb_position", "bb_upper", "bb_lower",
                    "atr_14", "atr_50", "rolling_std", "parkinson_vol",
                    "garman_klass_vol", "adx", "ema_50_slope"]
        if any(pd.isna(row.get(c, np.nan)) for c in req_cols):
            continue
        
        fuzzy_score = compute_fuzzy_signal(sim, row["rsi"], row["stoch_k"], row["bb_position"])
        fuzzy_signal = classify_signal(fuzzy_score, CONSENSUS_THRESHOLD)
        if fuzzy_signal == "HOLD":
            continue
        
        if not (ADX_MIN <= row["adx"] <= ADX_MAX):
            continue
        
        if EMA_FILTER == "with_slope":
            if "BUY" in fuzzy_signal and row["ema_50_slope"] < 0:
                continue
            if "SELL" in fuzzy_signal and row["ema_50_slope"] > 0:
                continue
        elif EMA_FILTER == "against_slope":
            if "BUY" in fuzzy_signal and row["ema_50_slope"] > 0:
                continue
            if "SELL" in fuzzy_signal and row["ema_50_slope"] < 0:
                continue
        
        open_orders = [o for o in orders if o.status in {"PENDING", "FILLED"}]
        if len(open_orders) >= MAX_OPEN_ORDERS:
            continue
        
        sl_pips = float(np.clip(
            (row["atr_14"] / PIP_SIZE) * SL_MULTIPLIER_SCALE,
            SL_MIN_PIPS, SL_MAX_PIPS
        ))
        
        if use_session_tuning and session_tuner:
            session_name = session_tuner.get_current_session(now)
            orig_sl = sl_pips
            sl_pips = session_tuner.adjust_sl(sl_pips, session_name)
            if sl_pips != orig_sl:
                session_adjs += 1
        
        base_lot = calculate_lot_size(balance, sl_pips, regime)
        if base_lot <= 0:
            continue
        
        lot = base_lot
        if use_trailing_lot and trailing_lot_state:
            prev_lot = lot
            lot = round(base_lot * trailing_lot_state.get_multiplier(), 2)
            lot = min(lot, LOT_MAX)
            if lot > prev_lot:
                trailing_lot_increases += 1
        
        direction = "BUY" if "BUY" in fuzzy_signal else "SELL"
        order_type = f"{direction}_LIMIT"
        limit_price = calculate_limit_price(
            sim, close, row["bb_upper"], row["bb_lower"],
            row["rsi"], row["stoch_k"], direction
        )
        if limit_price is None:
            continue
        
        tp_rr = TP_RR
        if regime == "shock":
            tp_rr = max(TP_RR, SL_MULTIPLIERS["shock"])
        
        order = place_limit_order(order_type, limit_price, sl_pips, lot, i, tp_rr=tp_rr)
        if USE_MIDLINE_TP:
            min_tp = sl_pips * PIP_SIZE * 0.25
            if order.order_type == "BUY_LIMIT":
                order.tp = round(max(row["bb_middle"], order.limit_price + min_tp), 2)
            else:
                order.tp = round(min(row["bb_middle"], order.limit_price - min_tp), 2)
        order.regime = regime
        order.fuzzy_score = fuzzy_score
        orders.append(order)
    
    # Close remaining
    last_close = float(df["close"].iloc[-1])
    for order in orders:
        if order.status == "FILLED" and order.fill_price:
            if order.order_type == "BUY_LIMIT":
                order.pnl = round((last_close - order.fill_price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
            else:
                order.pnl = round((order.fill_price - last_close) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
            order.status = "CLOSED"
            balance += order.pnl
            equity_curve.append(balance)
            trades.append({"type": order.order_type, "pnl": order.pnl, "status": order.status})
    
    # Calculate metrics
    total_trades = len([t for t in trades if t["status"] == "CLOSED"])
    wins = len([t for t in trades if t["pnl"] > 0])
    losses = len([t for t in trades if t["pnl"] < 0])
    win_rate = wins / total_trades if total_trades > 0 else 0.0
    total_pnl = sum(t["pnl"] for t in trades)
    
    # Max drawdown
    peak = equity_curve[0]
    max_dd = 0.0
    for val in equity_curve:
        peak = max(peak, val)
        if peak > 0:
            max_dd = max(max_dd, (peak - val) / peak)
    
    # Sharpe
    if len(equity_curve) >= 3:
        returns = np.diff(equity_curve) / np.array(equity_curve[:-1])
        sharpe = (returns.mean() / returns.std() * np.sqrt(288 * 252)) if returns.std() > 0 else 0.0
    else:
        sharpe = 0.0
    
    # Profit factor
    gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    pf = gross_profit / gross_loss if gross_loss > 0 else float('inf') if gross_profit > 0 else 0.0
    
    return {
        "feature": feature_name,
        "initial_balance": ACCOUNT_BALANCE,
        "final_balance": balance,
        "net_pnl": total_pnl,
        "return_pct": (balance / ACCOUNT_BALANCE - 1) * 100,
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "max_drawdown": max_dd,
        "sharpe_ratio": sharpe,
        "profit_factor": pf,
        "atr_trailing_activations": atr_activations,
        "trailing_lot_increases": trailing_lot_increases,
        "near_fill_cancellations": near_fill_cancels,
        "profit_lock_engagements": 0,
        "session_adjustments": session_adjs,
    }
