"""
Order and execution logic for GoldTrader6.

Backtests use an in-memory order model. LIVE mode can send real MT5 pending
orders to a demo/paper account, guarded by PAPER_TRADE_ONLY by default.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional

import numpy as np

from config import (
    ALLOW_REAL_TRADING,
    ENTRY_BUFFER,
    LOT_MAX,
    MT5_DEVIATION,
    MT5_DRY_RUN,
    MT5_MAGIC,
    NEAR_FILL_ATR_MULT,
    NEAR_FILL_ENABLED,
    NEAR_FILL_MAX_AGE_CANDLES,
    ORDER_MAX_AGE_BARS,
    PAPER_TRADE_ONLY,
    PIP_SIZE,
    PIP_VALUE_PER_LOT,
    PROFIT_LOCK_ENABLED,
    PROFIT_LOCK_MULTIPLIER,
    PROFIT_LOCK_RISK_PERCENT,
    PROFIT_LOCK_STOP_PERCENT,
    SESSION_TUNING_ENABLED,
    TIMEZONE_OFFSET,
    TRAILING_FACTOR,
    TRAILING_LOT_ENABLED,
    WIN_STREAK_FOR_TRAIL,
    TRAILING_LOT_MULTIPLIER,
    TF_TRAILING_ATR_BASED,
    TF_BE_ATR_MULT,
    TF_BE_LOCK_ATR_MULT,
    TF_S1_ACT_ATR_MULT,
    TF_S1_TRAIL_ATR_MULT,
    TF_S2_ACT_ATR_MULT,
    TF_S2_TRAIL_ATR_MULT,
)
from data_module import initialize_mt5
from fuzzy_module import CONSENSUS_THRESHOLD, classify_signal, compute_fuzzy_signal


MAX_CONSECUTIVE_LOSSES = 3
CIRCUIT_PAUSE_MINUTES = 30
BB_PROJECTION_BUFFER = ENTRY_BUFFER


# =============================================================================
# PHASE 2: ATR TRAILING STOP
# =============================================================================

@dataclass
class ATRTrailingState:
    """Tracks ATR trailing stop progression for a filled order."""
    order_id: int
    be_triggered: bool = False
    s1_triggered: bool = False
    s2_triggered: bool = False
    best_sl: Optional[float] = None
    # Track entry for regime-aware adjustments
    entry_price: Optional[float] = None
    # Track if this is a winning trade to apply stricter trailing
    is_profitable: bool = False
    
    def reset(self) -> None:
        self.be_triggered = False
        self.s1_triggered = False
        self.s2_triggered = False
        self.best_sl = None


def update_atr_trailing_stop(
    order: Order,
    atr_pips: float,
    current_price: float,
    state: Optional[ATRTrailingState] = None,
    regime: str = "normal",
    adx_value: float = 25.0,
) -> Optional[ATRTrailingState]:
    """
    Apply adaptive ATR-based trailing stop with regime awareness.

    Improvements over original:
    1. Regime-aware multipliers (calm/trending vs volatile markets)
    2. ADX-based adjustment (strong trend = tighter trailing)
    3. Minimum profit threshold before trailing activates
    4. Soft start: don't trail until trade is safely in profit

    Args:
        order: Filled order with fill_price
        atr_pips: ATR value in pips
        current_price: Current market price
        state: ATRTrailingState tracker for this order
        regime: Current market regime (normal/calm/shock)
        adx_value: Current ADX for trend strength

    Returns:
        Updated ATRTrailingState if order is FILLED and feature enabled, None otherwise
    """
    if not TF_TRAILING_ATR_BASED:
        return None
    if order.status != "FILLED" or order.fill_price is None:
        return None

    if state is None:
        state = ATRTrailingState(order_id=order.order_id, entry_price=order.fill_price)

    pip_value = PIP_SIZE
    profit_pips = (current_price - order.fill_price) / pip_value if order.order_type == "BUY_LIMIT" \
        else (order.fill_price - current_price) / pip_value
    
    # Only trail if trade is profitable
    if profit_pips <= 0:
        return state
    
    # Regime-aware multiplier adjustment
    # Calm markets: be more patient, wider thresholds
    # Trending (high ADX): can trail tighter
    regime_multiplier = 1.0
    if regime == "calm":
        regime_multiplier = 1.5  # 50% wider thresholds in calm markets
    elif regime == "shock":
        regime_multiplier = 0.8  # Tighter in shock to protect profits
    elif adx_value > 30:
        regime_multiplier = 0.9  # Slightly tighter in strong trends
    
    # Calculate thresholds with regime adjustment
    be_activation = atr_pips * TF_BE_ATR_MULT * regime_multiplier
    be_lock = atr_pips * TF_BE_LOCK_ATR_MULT * regime_multiplier
    s1_activation = atr_pips * TF_S1_ACT_ATR_MULT * regime_multiplier
    s1_distance = atr_pips * TF_S1_TRAIL_ATR_MULT * regime_multiplier
    s2_activation = atr_pips * TF_S2_ACT_ATR_MULT * regime_multiplier
    s2_distance = atr_pips * TF_S2_TRAIL_ATR_MULT * regime_multiplier
    
    # Minimum profit threshold: don't trail until at least 1.5 ATR profit
    min_profit_threshold = atr_pips * 1.5
    if profit_pips < min_profit_threshold:
        return state

    new_sl = order.current_sl

    # Step 0: Breakeven (with soft lock)
    if not state.be_triggered and profit_pips >= be_activation:
        state.be_triggered = True
        state.best_sl = round(order.fill_price + be_lock * pip_value, 2) if order.order_type == "BUY_LIMIT" \
            else round(order.fill_price - be_lock * pip_value, 2)
        state.is_profitable = True

    # Step 1: S1 trailing (only after BE is triggered)
    if state.be_triggered and not state.s1_triggered and profit_pips >= s1_activation:
        state.s1_triggered = True
        trail = s1_distance * pip_value
        candidate = round(current_price - trail, 2) if order.order_type == "BUY_LIMIT" \
            else round(current_price + trail, 2)
        if state.best_sl is None or (order.order_type == "BUY_LIMIT" and candidate > state.best_sl) \
                or (order.order_type == "SELL_LIMIT" and candidate < state.best_sl):
            state.best_sl = candidate

    # Step 2: S2 trailing (tighten further, only after S1)
    if state.s1_triggered and profit_pips >= s2_activation:
        state.s2_triggered = True
        trail = s2_distance * pip_value
        candidate = round(current_price - trail, 2) if order.order_type == "BUY_LIMIT" \
            else round(current_price + trail, 2)
        if state.best_sl is None or (order.order_type == "BUY_LIMIT" and candidate > state.best_sl) \
                or (order.order_type == "SELL_LIMIT" and candidate < state.best_sl):
            state.best_sl = candidate

    # Apply best SL (only if better than current)
    if state.best_sl is not None:
        if order.order_type == "BUY_LIMIT":
            if state.best_sl > order.current_sl:
                new_sl = state.best_sl
        else:
            if state.best_sl < order.current_sl:
                new_sl = state.best_sl
        order.current_sl = new_sl

    return state


# =============================================================================
# PHASE 2: TRAILING LOT
# =============================================================================

@dataclass
class TrailingLotState:
    """Tracks consecutive wins for trailing lot increase."""
    consecutive_wins: int = 0
    base_lot: float = 0.0

    def record_win(self) -> None:
        self.consecutive_wins += 1

    def record_loss(self) -> None:
        self.consecutive_wins = 0

    def get_multiplier(self) -> float:
        if not TRAILING_LOT_ENABLED:
            return 1.0
        if self.consecutive_wins >= WIN_STREAK_FOR_TRAIL:
            return min(TRAILING_LOT_MULTIPLIER, LOT_MAX / max(self.base_lot, 0.01))
        return 1.0


def get_trailing_lot(base_lot: float, state: TrailingLotState) -> float:
    """
    Calculate lot size with trailing lot multiplier.

    Args:
        base_lot: Base calculated lot size
        state: TrailingLotState tracker

    Returns:
        Adjusted lot size (may be increased if in winning streak)
    """
    if not TRAILING_LOT_ENABLED:
        return base_lot

    state.base_lot = base_lot
    return round(base_lot * state.get_multiplier(), 2)


# Global instances for use across the main trading loop
# Global instances (defined after classes below via get_* functions)


# =============================================================================
# PHASE 3: NEAR-FILL MECHANISM
# =============================================================================

@dataclass
class NearFillState:
    """Tracks near-fill management for pending orders."""
    last_check_bar: int = -1
    refreshed_orders: int = 0


def check_near_fill_orders(
    orders: List[Order],
    current_price: float,
    atr_pips: float,
    current_bar: int,
    state: Optional[NearFillState] = None,
) -> List[Order]:
    """
    Check and refresh pending orders that are near current price.

    When a pending order's limit price is within ATR-based threshold of current
    price, and the order has aged beyond NEAR_FILL_MAX_AGE_CANDLES, cancel it
    and optionally recreate it closer to current price to avoid stale orders.

    Args:
        orders: List of Order objects
        current_price: Current market price
        atr_pips: ATR value in pips
        current_bar: Current bar index
        state: NearFillState tracker

    Returns:
        List of cancelled Order objects
    """
    if not NEAR_FILL_ENABLED or atr_pips <= 0:
        return []

    if state is None:
        state = NearFillState()

    if current_bar == state.last_check_bar:
        return []

    state.last_check_bar = current_bar
    cancelled: List[Order] = []
    threshold_pips = atr_pips * NEAR_FILL_ATR_MULT
    threshold_price = threshold_pips * PIP_SIZE

    for order in orders:
        if order.status != "PENDING":
            continue

        age = current_bar - order.placed_at_bar
        if age < NEAR_FILL_MAX_AGE_CANDLES:
            continue

        distance = abs(current_price - order.limit_price)
        if distance <= threshold_price:
            cancel_order(order, reason=f"near-fill: price {current_price:.2f} within {threshold_pips:.1f}p of {order.limit_price:.2f}")
            order.status = "CANCELLED"
            cancelled.append(order)
            state.refreshed_orders += 1

    return cancelled


def refresh_pending_orders(
    orders: List[Order],
    cancelled: List[Order],
    current_price: float,
    atr_pips: float,
    sl_pips: float,
    lot: float,
    current_bar: int,
    tp_rr: float = 2.0,
    max_age_bars: int = ORDER_MAX_AGE_BARS,
) -> List[Order]:
    """
    Recreate cancelled near-fill orders at a refreshed price.

    Args:
        orders: Current order list (to append new orders)
        cancelled: Orders cancelled by check_near_fill_orders
        current_price: Current market price
        atr_pips: ATR in pips
        sl_pips: Stop loss in pips for new orders
        lot: Lot size for new orders
        current_bar: Current bar index
        tp_rr: Reward-risk ratio
        max_age_bars: Maximum age before expiry

    Returns:
        List of newly placed Order objects
    """
    if not cancelled:
        return []

    new_orders: List[Order] = []
    buffer_pips = atr_pips * NEAR_FILL_ATR_MULT * 0.5
    buffer_price = buffer_pips * PIP_SIZE

    for old in cancelled:
        if old.order_type == "BUY_LIMIT":
            new_limit = round(current_price + buffer_price, 2)
        else:
            new_limit = round(current_price - buffer_price, 2)

        sl_distance = sl_pips * PIP_SIZE
        if old.order_type == "BUY_LIMIT":
            new_sl = round(new_limit - sl_distance, 2)
            new_tp = round(new_limit + sl_distance * tp_rr, 2)
        else:
            new_sl = round(new_limit + sl_distance, 2)
            new_tp = round(new_limit - sl_distance * tp_rr, 2)

        new_order = Order(
            order_id=_next_id(),
            order_type=old.order_type,
            limit_price=new_limit,
            sl=new_sl,
            tp=new_tp,
            lot=lot,
            placed_at_bar=current_bar,
        )
        print(
            f"[exec] Near-fill refresh #{new_order.order_id} from #{old.order_id} "
            f"@{old.limit_price:.2f}→{new_limit:.2f}"
        )
        orders.append(new_order)
        new_orders.append(new_order)

    return new_orders


# =============================================================================
# PHASE 3: PROFIT LOCK MANAGER
# =============================================================================

@dataclass
class ProfitLockManager:
    """
    Locks in profits when balance reaches a target, reduces risk.

    When balance >= initial_balance * PROFIT_LOCK_MULTIPLIER, switch to
    a lower risk percentage. If equity drops from peak by
    PROFIT_LOCK_STOP_PERCENT, halt trading.
    """
    initial_balance: float = 10_000.0
    peak_balance: float = 10_000.0
    locked: bool = False
    stop_triggered: bool = False

    def check(
        self,
        current_balance: float,
        current_equity: float,
    ) -> str:
        """
        Check and update profit lock status.

        Args:
            current_balance: Current account balance (realized P&L)
            current_equity: Current equity (balance + open P&L)

        Returns:
            Status string: "normal", "locked", "stopped"
        """
        if not PROFIT_LOCK_ENABLED:
            return "normal"

        self.peak_balance = max(self.peak_balance, current_balance)

        if not self.locked:
            if current_balance >= self.initial_balance * PROFIT_LOCK_MULTIPLIER:
                self.locked = True
                print(
                    f"[exec] Profit lock ENGAGED: balance ${current_balance:,.2f} "
                    f">= {PROFIT_LOCK_MULTIPLIER}x initial. Risk reduced to {PROFIT_LOCK_RISK_PERCENT}%"
                )

        if self.locked and not self.stop_triggered:
            drawdown = (self.peak_balance - current_equity) / self.peak_balance * 100.0
            if drawdown >= PROFIT_LOCK_STOP_PERCENT:
                self.stop_triggered = True
                print(
                    f"[exec] Profit lock STOP: equity ${current_equity:,.2f} dropped "
                    f"{drawdown:.1f}% from peak ${self.peak_balance:,.2f}"
                )
                return "stopped"

        if self.stop_triggered:
            return "stopped"
        if self.locked:
            return "locked"
        return "normal"

    def get_risk_percent(self, base_risk: float) -> float:
        """Return adjusted risk percent based on lock status."""
        if not PROFIT_LOCK_ENABLED:
            return base_risk
        if self.locked:
            return PROFIT_LOCK_RISK_PERCENT
        return base_risk

    def reset(self) -> None:
        """Reset profit lock state."""
        self.locked = False
        self.stop_triggered = False
        self.peak_balance = self.initial_balance


# =============================================================================
# PHASE 4: SESSION TUNING
# =============================================================================

@dataclass
class SessionConfig:
    """Configuration parameters for a trading session."""
    name: str
    start_hour: int
    end_hour: int
    atr_mult: float = 1.0
    sl_mult: float = 1.0
    tp_mult: float = 1.0
    risk_mult: float = 1.0


@dataclass
class SessionTuner:
    """
    Session-aware parameter tuning.

    Adjusts ATR multipliers, SL/TP, and risk based on Forex session times.
    Designed for UTC+7 (Vietnam) timezone.
    """
    tz_offset: int = TIMEZONE_OFFSET

    def __post_init__(self) -> None:
        self.sessions = [
            SessionConfig("Asia", start_hour=0, end_hour=9, atr_mult=0.85, sl_mult=0.90, tp_mult=0.85, risk_mult=0.8),
            SessionConfig("Europe", start_hour=8, end_hour=17, atr_mult=1.0, sl_mult=1.0, tp_mult=1.0, risk_mult=1.0),
            SessionConfig("London", start_hour=8, end_hour=12, atr_mult=1.1, sl_mult=1.05, tp_mult=1.1, risk_mult=1.1),
            SessionConfig("NY", start_hour=13, end_hour=21, atr_mult=1.05, sl_mult=1.0, tp_mult=1.05, risk_mult=1.05),
            SessionConfig("Overlap", start_hour=13, end_hour=17, atr_mult=1.15, sl_mult=1.10, tp_mult=1.15, risk_mult=1.15),
        ]

    def get_current_session(self, now_utc: datetime) -> str:
        """Return name of the active trading session."""
        if not SESSION_TUNING_ENABLED:
            return "default"

        utc_hour = (now_utc.hour + self.tz_offset) % 24

        for session in self.sessions:
            if session.start_hour <= utc_hour < session.end_hour:
                return session.name
        return "default"

    def get_session_config(self, session_name: str) -> SessionConfig:
        """Return config for a session name."""
        for session in self.sessions:
            if session.name == session_name:
                return session
        return SessionConfig("default", start_hour=0, end_hour=24)

    def adjust_atr(self, atr_pips: float, session_name: str) -> float:
        """Apply session multiplier to ATR pips."""
        if not SESSION_TUNING_ENABLED:
            return atr_pips
        cfg = self.get_session_config(session_name)
        return round(atr_pips * cfg.atr_mult, 2)

    def adjust_sl(self, sl_pips: float, session_name: str) -> float:
        """Apply session multiplier to stop loss."""
        if not SESSION_TUNING_ENABLED:
            return sl_pips
        cfg = self.get_session_config(session_name)
        return round(sl_pips * cfg.sl_mult, 2)

    def adjust_tp(self, tp_pips: float, session_name: str) -> float:
        """Apply session multiplier to take profit."""
        if not SESSION_TUNING_ENABLED:
            return tp_pips
        cfg = self.get_session_config(session_name)
        return round(tp_pips * cfg.tp_mult, 2)

    def adjust_risk(self, risk_percent: float, session_name: str) -> float:
        """Apply session multiplier to risk percent."""
        if not SESSION_TUNING_ENABLED:
            return risk_percent
        cfg = self.get_session_config(session_name)
        return round(risk_percent * cfg.risk_mult, 4)


@dataclass
class Order:
    order_id: int
    order_type: str
    limit_price: float
    sl: float
    tp: float
    lot: float
    placed_at_bar: int
    status: str = "PENDING"
    fill_price: Optional[float] = None
    fill_bar: Optional[int] = None
    current_sl: Optional[float] = None
    pnl: float = 0.0
    regime: str = ""
    fuzzy_score: float = 0.0
    mt5_ticket: Optional[int] = None
    atr_trailing: Optional[ATRTrailingState] = None

    def __post_init__(self) -> None:
        self.current_sl = self.sl


@dataclass
class CircuitBreaker:
    consecutive_losses: int = 0
    paused_until: Optional[datetime] = None

    def is_paused(self, now: datetime) -> bool:
        if self.paused_until and now < self.paused_until:
            return True
        if self.paused_until and now >= self.paused_until:
            self.paused_until = None
            self.consecutive_losses = 0
        return False

    def record_loss(self, now: datetime) -> None:
        self.consecutive_losses += 1
        if self.consecutive_losses >= MAX_CONSECUTIVE_LOSSES:
            self.paused_until = now + timedelta(minutes=CIRCUIT_PAUSE_MINUTES)
            print(f"[exec] Circuit breaker activated until {self.paused_until}")

    def record_win(self) -> None:
        self.consecutive_losses = 0
        self.paused_until = None


_order_counter = 0


def _next_id() -> int:
    global _order_counter
    _order_counter += 1
    return _order_counter


def _project_rsi(current_rsi: float, direction: str) -> float:
    return max(current_rsi - 5.0, 1.0) if direction == "BUY" else min(current_rsi + 5.0, 99.0)


def _project_stoch(current_stoch: float, direction: str) -> float:
    return max(current_stoch - 8.0, 1.0) if direction == "BUY" else min(current_stoch + 8.0, 99.0)


def calculate_limit_price(
    sim,
    close: float,
    bb_upper: float,
    bb_lower: float,
    rsi: float,
    stoch_k: float,
    direction: str,
    threshold: float = CONSENSUS_THRESHOLD,
) -> Optional[float]:
    """
    Estimate a pending limit price where the next candle would trigger the
    mean-reversion fuzzy signal.
    """
    if bb_upper <= bb_lower:
        return None

    band_width = bb_upper - bb_lower
    buffer = band_width * BB_PROJECTION_BUFFER

    if direction == "BUY":
        limit_price = min(close - PIP_SIZE, bb_lower - buffer)
    else:
        limit_price = max(close + PIP_SIZE, bb_upper + buffer)

    projected_bb_pos = (limit_price - bb_lower) / band_width
    projected_score = compute_fuzzy_signal(
        sim,
        _project_rsi(rsi, direction),
        _project_stoch(stoch_k, direction),
        projected_bb_pos,
    )
    projected_signal = classify_signal(projected_score, threshold)

    if direction == "BUY" and "BUY" in projected_signal:
        return round(float(limit_price), 2)
    if direction == "SELL" and "SELL" in projected_signal:
        return round(float(limit_price), 2)
    return None


def place_limit_order(
    order_type: str,
    limit_price: float,
    sl_pips: float,
    lot: float,
    current_bar: int,
    tp_rr: float = 2.0,
) -> Order:
    """Create a simulated pending limit order."""
    sl_distance = sl_pips * PIP_SIZE

    if order_type == "BUY_LIMIT":
        sl = round(limit_price - sl_distance, 2)
        tp = round(limit_price + sl_distance * tp_rr, 2)
    elif order_type == "SELL_LIMIT":
        sl = round(limit_price + sl_distance, 2)
        tp = round(limit_price - sl_distance * tp_rr, 2)
    else:
        raise ValueError(f"Unsupported order_type: {order_type}")

    order = Order(
        order_id=_next_id(),
        order_type=order_type,
        limit_price=round(float(limit_price), 2),
        sl=sl,
        tp=tp,
        lot=float(lot),
        placed_at_bar=current_bar,
    )
    print(
        f"[exec] Placed {order_type} #{order.order_id} | "
        f"price={order.limit_price:.2f} sl={sl:.2f} tp={tp:.2f} lot={lot:.2f}"
    )
    return order


def cancel_order(order: Order, reason: str = "cancelled") -> None:
    if order.status == "PENDING":
        order.status = "CANCELLED"
        print(f"[exec] Cancelled #{order.order_id}: {reason}")


def expire_old_orders(orders: List[Order], current_bar: int) -> List[Order]:
    for order in orders:
        if order.status == "PENDING" and current_bar - order.placed_at_bar >= ORDER_MAX_AGE_BARS:
            cancel_order(order, reason=f"expired after {current_bar - order.placed_at_bar} bars")
    return orders


def check_fill(order: Order, bar_high: float, bar_low: float, current_bar: int) -> bool:
    if order.status != "PENDING":
        return False

    if order.order_type == "BUY_LIMIT" and bar_low <= order.limit_price:
        order.fill_price = order.limit_price
        order.fill_bar = current_bar
        order.status = "FILLED"
        print(f"[exec] Filled BUY #{order.order_id} @ {order.fill_price:.2f}")
        return True

    if order.order_type == "SELL_LIMIT" and bar_high >= order.limit_price:
        order.fill_price = order.limit_price
        order.fill_bar = current_bar
        order.status = "FILLED"
        print(f"[exec] Filled SELL #{order.order_id} @ {order.fill_price:.2f}")
        return True

    return False


def update_trailing_sl(
    order: Order,
    current_price: float,
    dynamic_sl_pips: float,
    trailing_factor: float = TRAILING_FACTOR,
) -> None:
    if order.status != "FILLED":
        return

    trail_distance = dynamic_sl_pips * PIP_SIZE * trailing_factor
    if order.order_type == "BUY_LIMIT":
        new_sl = round(current_price - trail_distance, 2)
        if order.current_sl is None or new_sl > order.current_sl:
            order.current_sl = new_sl
    else:
        new_sl = round(current_price + trail_distance, 2)
        if order.current_sl is None or new_sl < order.current_sl:
            order.current_sl = new_sl


def _pnl(price_delta: float, lot: float) -> float:
    pips = price_delta / PIP_SIZE
    return round(pips * lot * PIP_VALUE_PER_LOT, 2)


def check_exit(order: Order, bar_high: float, bar_low: float) -> bool:
    """Close simulated filled orders when SL/TP is touched."""
    if order.status != "FILLED" or order.fill_price is None or order.current_sl is None:
        return False

    if order.order_type == "BUY_LIMIT":
        if bar_low <= order.current_sl:
            order.pnl = _pnl(order.current_sl - order.fill_price, order.lot)
            order.status = "CLOSED"
            print(f"[exec] Closed BUY #{order.order_id} at SL | pnl={order.pnl:.2f}")
            return True
        if bar_high >= order.tp:
            order.pnl = _pnl(order.tp - order.fill_price, order.lot)
            order.status = "CLOSED"
            print(f"[exec] Closed BUY #{order.order_id} at TP | pnl={order.pnl:.2f}")
            return True
    else:
        if bar_high >= order.current_sl:
            order.pnl = _pnl(order.fill_price - order.current_sl, order.lot)
            order.status = "CLOSED"
            print(f"[exec] Closed SELL #{order.order_id} at SL | pnl={order.pnl:.2f}")
            return True
        if bar_low <= order.tp:
            order.pnl = _pnl(order.fill_price - order.tp, order.lot)
            order.status = "CLOSED"
            print(f"[exec] Closed SELL #{order.order_id} at TP | pnl={order.pnl:.2f}")
            return True

    return False


def check_circuit_breaker(cb: CircuitBreaker, garch_regime: str, now: datetime) -> bool:
    if garch_regime == "black_swan":
        print("[exec] Circuit breaker: black_swan regime blocks new orders.")
        return True
    if cb.is_paused(now):
        remaining = int((cb.paused_until - now).total_seconds() // 60) if cb.paused_until else 0
        print(f"[exec] Circuit breaker: paused for {remaining} more minutes.")
        return True
    return False


def _check_mt5_account_guard(mt5) -> None:
    account = mt5.account_info()
    if account is None:
        raise RuntimeError(f"MT5 account_info failed: {mt5.last_error()}")

    real_mode = getattr(mt5, "ACCOUNT_TRADE_MODE_REAL", 2)
    if PAPER_TRADE_ONLY and not ALLOW_REAL_TRADING and account.trade_mode == real_mode:
        raise RuntimeError(
            "MT5 account is REAL. Refusing to trade because PAPER_TRADE_ONLY=true. "
            "Use a demo account or set ALLOW_REAL_TRADING=true intentionally."
        )


def _normalize_price(mt5, symbol: str, price: float) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"MT5 symbol_info failed for {symbol}: {mt5.last_error()}")

    tick = info.trade_tick_size or info.point or PIP_SIZE
    digits = int(info.digits)
    return round(round(float(price) / tick) * tick, digits)


def _normalize_volume(mt5, symbol: str, lot: float) -> float:
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"MT5 symbol_info failed for {symbol}: {mt5.last_error()}")

    step = info.volume_step or 0.01
    volume = np.floor(float(lot) / step) * step
    volume = max(info.volume_min, min(volume, info.volume_max))
    return round(float(volume), 2)


def place_mt5_limit_order(
    symbol: str,
    order_type: str,
    limit_price: float,
    sl: float,
    tp: float,
    lot: float,
    comment: str = "GoldTrader6 paper",
) -> Dict[str, object]:
    """Send a pending limit order to MT5."""
    mt5 = initialize_mt5()
    try:
        _check_mt5_account_guard(mt5)
        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"MT5 symbol_select failed for {symbol}: {mt5.last_error()}")

        mt5_type = {
            "BUY_LIMIT": mt5.ORDER_TYPE_BUY_LIMIT,
            "SELL_LIMIT": mt5.ORDER_TYPE_SELL_LIMIT,
        }.get(order_type)
        if mt5_type is None:
            raise ValueError(f"Unsupported MT5 order_type: {order_type}")

        request = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": _normalize_volume(mt5, symbol, lot),
            "type": mt5_type,
            "price": _normalize_price(mt5, symbol, limit_price),
            "sl": _normalize_price(mt5, symbol, sl),
            "tp": _normalize_price(mt5, symbol, tp),
            "deviation": MT5_DEVIATION,
            "magic": MT5_MAGIC,
            "comment": comment[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }

        if MT5_DRY_RUN:
            return {"ok": True, "dry_run": True, "request": request}

        result = mt5.order_send(request)
        if result is None:
            return {"ok": False, "error": mt5.last_error(), "request": request}

        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        return {
            "ok": ok,
            "retcode": result.retcode,
            "comment": result.comment,
            "order": getattr(result, "order", None),
            "request": request,
        }
    finally:
        mt5.shutdown()


def cancel_mt5_pending_orders(symbol: str, magic: int = MT5_MAGIC) -> int:
    """Cancel all pending MT5 orders for this symbol/magic."""
    mt5 = initialize_mt5()
    cancelled = 0
    try:
        _check_mt5_account_guard(mt5)
        orders = mt5.orders_get(symbol=symbol) or []
        for order in orders:
            if getattr(order, "magic", None) != magic:
                continue
            request = {
                "action": mt5.TRADE_ACTION_REMOVE,
                "order": order.ticket,
                "symbol": symbol,
                "magic": magic,
                "comment": "GoldTrader6 cancel",
            }
            if MT5_DRY_RUN:
                cancelled += 1
                continue
            result = mt5.order_send(request)
            if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                cancelled += 1
        return cancelled
    finally:
        mt5.shutdown()


def get_mt5_exposure_count(symbol: str, magic: int = MT5_MAGIC) -> int:
    """Count existing MT5 positions and pending orders for this system."""
    mt5 = initialize_mt5()
    try:
        _check_mt5_account_guard(mt5)
        positions = mt5.positions_get(symbol=symbol) or []
        orders = mt5.orders_get(symbol=symbol) or []
        count = 0
        for item in list(positions) + list(orders):
            if getattr(item, "magic", None) == magic:
                count += 1
        return count
    finally:
        mt5.shutdown()


# =============================================================================
# Global singleton instances
# =============================================================================

_global_trailing_lot = TrailingLotState()
_global_near_fill = NearFillState()
_global_profit_lock = ProfitLockManager()
_global_session_tuner = SessionTuner()


def get_global_trailing_lot_state() -> TrailingLotState:
    """Return the global TrailingLotState instance."""
    return _global_trailing_lot


def get_global_profit_lock() -> ProfitLockManager:
    """Return the global ProfitLockManager instance."""
    return _global_profit_lock


def get_global_session_tuner() -> SessionTuner:
    """Return the global SessionTuner instance."""
    return _global_session_tuner


if __name__ == "__main__":
    from data_module import get_data
    from fuzzy_module import build_fuzzy_system
    from indicator_module import calculate_all

    print("=" * 60)
    print("  execution_module.py -- Self Test")
    print("=" * 60)

    df = get_data(path="xauusd_m5.csv", mode="csv")
    df = calculate_all(df, compute_garch=False).dropna(subset=["rsi", "stoch_k", "bb_position", "atr_14"])
    system = build_fuzzy_system()
    sample = df.iloc[-50]

    for direction in ["BUY", "SELL"]:
        price = calculate_limit_price(
            system,
            close=sample["close"],
            bb_upper=sample["bb_upper"],
            bb_lower=sample["bb_lower"],
            rsi=sample["rsi"],
            stoch_k=sample["stoch_k"],
            direction=direction,
        )
        print(f"{direction}_LIMIT projection: {price}")

    orders: List[Order] = [
        place_limit_order("BUY_LIMIT", 5050.0, sl_pips=80, lot=0.05, current_bar=0),
        place_limit_order("SELL_LIMIT", 5090.0, sl_pips=80, lot=0.05, current_bar=0),
    ]

    bars = [
        (1, 5055.0, 5049.5, 5052.0),
        (2, 5062.0, 5051.0, 5060.0),
        (3, 5070.0, 5058.0, 5069.0),
        (4, 5091.0, 5065.0, 5088.0),
        (5, 5093.0, 5084.0, 5085.0),
        (6, 5085.0, 5070.0, 5072.0),
    ]

    for bar, high, low, close in bars:
        for order in orders:
            check_fill(order, high, low, bar)
        for order in orders:
            update_trailing_sl(order, close, dynamic_sl_pips=60)
            check_exit(order, high, low)
        expire_old_orders(orders, bar)

    cb = CircuitBreaker()
    now = datetime(2026, 3, 1, 12, 0)
    assert check_circuit_breaker(cb, "black_swan", now)
    assert not check_circuit_breaker(cb, "normal", now)
    for _ in range(3):
        cb.record_loss(now)
    assert cb.is_paused(now)

    print("\n[PASS] execution_module OK.")
