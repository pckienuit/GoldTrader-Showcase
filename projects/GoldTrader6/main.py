"""
GoldTrader6 orchestrator.

BACKTEST mode runs the fuzzy mean-reversion strategy over CSV data.
LIVE mode fetches the latest MT5 bars and sends paper/demo pending limit orders.
"""

from __future__ import annotations

import csv
import logging
import time
from datetime import datetime, time as dtime
from typing import Callable, List, Optional

import numpy as np
import pandas as pd

from anfis_risk_module import (
    SL_MULTIPLIERS,
    calculate_lot_size,
    detect_regime,
)
from config import (
    ACCOUNT_BALANCE,
    ADX_MAX,
    ADX_MIN,
    ALLOWED_REGIMES,
    ANFIS_PROXY_BSWAN_RATIO,
    ANFIS_PROXY_CALM_RATIO,
    ANFIS_PROXY_SHOCK_RATIO,
    COMPUTE_GARCH,
    CONSENSUS_THRESHOLD,
    CSV_PATH,
    GARCH_WINDOW,
    LOG_DIR,
    LOG_FILE,
    LOT_MAX,
    LOT_MIN,
    MAX_HOLD_BARS,
    MAX_OPEN_ORDERS,
    NEAR_FILL_ENABLED,
    EMA_FILTER,
    MODE,
    MT5_BARS,
    MT5_SYMBOL,
    MT5_TIMEFRAME,
    NEAR_FILL_ATR_MULT,
    NEAR_FILL_MAX_AGE_CANDLES,
    ORDER_MAX_AGE_BARS,
    PIP_SIZE,
    PIP_VALUE_PER_LOT,
    PROFIT_LOCK_ENABLED,
    PROFIT_LOCK_RISK_PERCENT,
    SL_MAX_PIPS,
    SL_MIN_PIPS,
    SL_MULTIPLIER_SCALE,
    STATE_PERSISTENCE_ENABLED,
    TF_TRAILING_ATR_BASED,
    TIMEZONE_OFFSET,
    TP_RR,
    TRADE_CSV,
    TRAILING_FACTOR,
    TRAILING_LOT_ENABLED,
    WIN_STREAK_FOR_TRAIL,
    TRAILING_LOT_MULTIPLIER,
    RISK_CALM_PCT,
    RISK_NORMAL_PCT,
    RISK_SHOCK_PCT,
    SESSION_TUNING_ENABLED,
    USE_MIDLINE_TP,
    WARMUP_BARS,
)
from data_module import get_data, initialize_mt5
from execution_module import (
    CircuitBreaker,
    NearFillState,
    Order,
    TrailingLotState,
    ProfitLockManager,
    SessionTuner,
    cancel_mt5_pending_orders,
    cancel_order,
    calculate_limit_price,
    check_circuit_breaker,
    check_exit,
    check_fill,
    check_near_fill_orders,
    expire_old_orders,
    get_mt5_exposure_count,
    get_trailing_lot,
    place_limit_order,
    place_mt5_limit_order,
    update_trailing_sl,
    update_atr_trailing_stop,
)
from state_module import StateManager, get_state_manager
from fuzzy_module import build_fuzzy_system, classify_signal, compute_fuzzy_signal
from indicator_module import calculate_all


log = logging.getLogger(__name__)


def setup_logging() -> None:
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def init_trade_csv() -> None:
    if TRADE_CSV.exists():
        return
    with open(TRADE_CSV, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "order_id",
                "type",
                "limit_price",
                "fill_price",
                "sl",
                "tp",
                "lot",
                "pnl",
                "status",
                "placed_bar",
                "fill_bar",
                "regime",
                "fuzzy_score",
                "mt5_ticket",
            ]
        )


def log_order(order: Order) -> None:
    with open(TRADE_CSV, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                order.order_id,
                order.order_type,
                order.limit_price,
                order.fill_price,
                order.sl,
                order.tp,
                order.lot,
                order.pnl,
                order.status,
                order.placed_at_bar,
                order.fill_bar,
                order.regime,
                round(order.fuzzy_score, 2),
                order.mt5_ticket,
            ]
        )


class BacktestMetrics:
    def __init__(self, initial_balance: float):
        self.initial_balance = initial_balance
        self.balance = initial_balance
        self.equity_curve: List[float] = [initial_balance]
        self.trades: List[dict] = []

    def record(self, order: Order) -> None:
        self.balance += order.pnl
        self.equity_curve.append(self.balance)
        self.trades.append({"type": order.order_type, "pnl": order.pnl, "status": order.status})

    @property
    def total_trades(self) -> int:
        return len([trade for trade in self.trades if trade["status"] == "CLOSED"])

    @property
    def wins(self) -> int:
        return len([trade for trade in self.trades if trade["pnl"] > 0])

    @property
    def losses(self) -> int:
        return len([trade for trade in self.trades if trade["pnl"] < 0])

    @property
    def win_rate(self) -> float:
        return self.wins / self.total_trades if self.total_trades else 0.0

    @property
    def total_pnl(self) -> float:
        return float(sum(trade["pnl"] for trade in self.trades))

    @property
    def max_drawdown(self) -> float:
        peak = self.equity_curve[0]
        max_dd = 0.0
        for value in self.equity_curve:
            peak = max(peak, value)
            max_dd = max(max_dd, (peak - value) / peak if peak > 0 else 0.0)
        return max_dd

    @property
    def sharpe_ratio(self) -> float:
        if len(self.equity_curve) < 3:
            return 0.0
        returns = np.diff(self.equity_curve) / np.array(self.equity_curve[:-1])
        if returns.std() == 0:
            return 0.0
        return float((returns.mean() / returns.std()) * np.sqrt(288 * 252))

    def print_report(self) -> None:
        log.info("=" * 55)
        log.info("  BACKTEST REPORT")
        log.info("=" * 55)
        log.info("  Period        : %s", CSV_PATH)
        log.info("  Initial Bal   : $%s", f"{self.initial_balance:,.2f}")
        log.info("  Final Bal     : $%s", f"{self.balance:,.2f}")
        log.info("  Net P&L       : $%s", f"{self.total_pnl:+,.2f}")
        log.info("  Return        : %+.2f%%", (self.balance / self.initial_balance - 1) * 100)
        log.info("  Total Trades  : %s", self.total_trades)
        log.info("  Win Rate      : %.1f%% (W=%s L=%s)", self.win_rate * 100, self.wins, self.losses)
        log.info("  Max Drawdown  : %.2f%%", self.max_drawdown * 100)
        log.info("  Sharpe Ratio  : %.2f", self.sharpe_ratio)
        log.info("=" * 55)


def _regime_from_row(row: pd.Series, garch_history: pd.Series) -> str:
    if COMPUTE_GARCH and not pd.isna(row.get("garch_forecast", np.nan)):
        return detect_regime(row["garch_forecast"], garch_history)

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


def _pnl_at_price(order: Order, price: float) -> float:
    if order.fill_price is None:
        return 0.0
    if order.order_type == "BUY_LIMIT":
        return round((price - order.fill_price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
    return round((order.fill_price - price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)


def _close_orders(
    orders: List[Order],
    newly_closed: List[Order],
    cb: CircuitBreaker,
    metrics: BacktestMetrics,
    now: datetime,
    trailing_lot_state: Optional[TrailingLotState] = None,
) -> None:
    for order in newly_closed:
        metrics.record(order)
        log_order(order)
        if order.pnl < 0:
            cb.record_loss(now)
            if trailing_lot_state and TRAILING_LOT_ENABLED:
                trailing_lot_state.record_loss()
        else:
            cb.record_win()
            if trailing_lot_state and TRAILING_LOT_ENABLED:
                trailing_lot_state.record_win()


def process_bar(
    bar_idx: int,
    row: pd.Series,
    df_full: pd.DataFrame,
    sim,
    orders: List[Order],
    cb: CircuitBreaker,
    metrics: BacktestMetrics,
    garch_history: pd.Series,
    external_open_order_count: int = 0,
    live_order_sender: Optional[Callable[[Order], dict]] = None,
    black_swan_handler: Optional[Callable[[], int]] = None,
    trailing_lot_state: Optional[TrailingLotState] = None,
    session_tuner: Optional[SessionTuner] = None,
    profit_lock: Optional[ProfitLockManager] = None,
) -> None:
    ts = row.name
    now = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else datetime.now()
    close = float(row["close"])
    high = float(row["high"])
    low = float(row["low"])

    regime = _regime_from_row(row, garch_history)

    expire_old_orders(orders, bar_idx)

    newly_closed: List[Order] = []
    for order in orders:
        if order.status == "PENDING":
            check_fill(order, high, low, bar_idx)
        if order.status == "FILLED":
            atr14_pips = float(row.get("atr_14", 0.0)) / PIP_SIZE if PIP_SIZE > 0 else 0.0
            adx_val = float(row.get("adx", 25.0))
            if TRAILING_FACTOR > 0:
                trailing_factor = 0.6 if regime == "shock" else TRAILING_FACTOR
                update_trailing_sl(order, close, dynamic_sl_pips=atr14_pips, trailing_factor=trailing_factor)
            if TF_TRAILING_ATR_BASED and atr14_pips > 0:
                atr_trailing_state = update_atr_trailing_stop(
                    order, atr14_pips, close, 
                    state=order.atr_trailing,
                    regime=regime,
                    adx_value=adx_val
                )
                if atr_trailing_state and atr_trailing_state.best_sl != order.current_sl:
                    order.atr_trailing = atr_trailing_state
            if check_exit(order, high, low):
                newly_closed.append(order)
            elif order.fill_bar is not None and bar_idx - order.fill_bar >= MAX_HOLD_BARS:
                order.pnl = _pnl_at_price(order, close)
                order.status = "CLOSED"
                newly_closed.append(order)

    _close_orders(orders, newly_closed, cb, metrics, now, trailing_lot_state=trailing_lot_state)

    if regime == "black_swan":
        for order in orders:
            cancel_order(order, reason="black_swan")
        if black_swan_handler:
            cancelled = black_swan_handler()
            log.warning("Black swan regime: cancelled %s MT5 pending orders.", cancelled)
        return

    if check_circuit_breaker(cb, regime, now):
        return

    # --- Profit Lock check ---
    if profit_lock and profit_lock.stop_triggered:
        return

    if regime not in ALLOWED_REGIMES:
        return

    required_cols = [
        "rsi",
        "stoch_k",
        "bb_position",
        "bb_upper",
        "bb_lower",
        "atr_14",
        "atr_50",
        "rolling_std",
        "parkinson_vol",
        "garman_klass_vol",
        "adx",
        "ema_50_slope",
    ]
    if any(pd.isna(row.get(column, np.nan)) for column in required_cols):
        return

    fuzzy_score = compute_fuzzy_signal(sim, row["rsi"], row["stoch_k"], row["bb_position"])
    fuzzy_signal = classify_signal(fuzzy_score, CONSENSUS_THRESHOLD)
    if fuzzy_signal == "HOLD":
        return

    if not (ADX_MIN <= row["adx"] <= ADX_MAX):
        return

    if EMA_FILTER == "with_slope":
        if "BUY" in fuzzy_signal and row["ema_50_slope"] < 0:
            return
        if "SELL" in fuzzy_signal and row["ema_50_slope"] > 0:
            return
    elif EMA_FILTER == "against_slope":
        if "BUY" in fuzzy_signal and row["ema_50_slope"] > 0:
            return
        if "SELL" in fuzzy_signal and row["ema_50_slope"] < 0:
            return

    open_orders = [order for order in orders if order.status in {"PENDING", "FILLED"}]
    if len(open_orders) + external_open_order_count >= MAX_OPEN_ORDERS:
        return

    sl_pips = float(
        np.clip(
            (row["atr_14"] / PIP_SIZE) * SL_MULTIPLIER_SCALE,
            SL_MIN_PIPS,
            SL_MAX_PIPS,
        )
    )
    # --- Session Tuning: adjust SL ---
    if session_tuner and SESSION_TUNING_ENABLED:
        session_name = session_tuner.get_current_session(now)
        sl_pips = session_tuner.adjust_sl(sl_pips, session_name)

    base_lot = calculate_lot_size(metrics.balance, sl_pips, regime)
    if base_lot <= 0:
        return

    # --- Trailing Lot: increase lot on winning streak ---
    lot = base_lot
    if trailing_lot_state and TRAILING_LOT_ENABLED:
        lot = get_trailing_lot(base_lot, trailing_lot_state)
        if lot != base_lot:
            log.debug("Trailing lot: %.4f -> %.4f (streak=%d)", base_lot, lot, trailing_lot_state.consecutive_wins)

    direction = "BUY" if "BUY" in fuzzy_signal else "SELL"
    order_type = f"{direction}_LIMIT"
    limit_price = calculate_limit_price(
        sim=sim,
        close=close,
        bb_upper=row["bb_upper"],
        bb_lower=row["bb_lower"],
        rsi=row["rsi"],
        stoch_k=row["stoch_k"],
        direction=direction,
    )
    if limit_price is None:
        return

    tp_rr = TP_RR
    if regime == "shock":
        tp_rr = max(TP_RR, SL_MULTIPLIERS["shock"])

    order = place_limit_order(order_type, limit_price, sl_pips, lot, bar_idx, tp_rr=tp_rr)
    if USE_MIDLINE_TP:
        min_tp_distance = sl_pips * PIP_SIZE * 0.25
        if order.order_type == "BUY_LIMIT":
            order.tp = round(max(row["bb_middle"], order.limit_price + min_tp_distance), 2)
        else:
            order.tp = round(min(row["bb_middle"], order.limit_price - min_tp_distance), 2)
    order.regime = regime
    order.fuzzy_score = fuzzy_score

    if live_order_sender:
        result = live_order_sender(order)
        if result.get("ok"):
            order.mt5_ticket = result.get("order")
            log.info("MT5 order accepted: %s", result)
        else:
            order.status = "REJECTED"
            log.error("MT5 order rejected: %s", result)

    orders.append(order)
    log.info(
        "BAR %5s | %s | regime=%s signal=%s score=%+.1f order=%s @ %.2f sl=%.0fp lot=%.2f",
        bar_idx,
        ts,
        regime,
        fuzzy_signal,
        fuzzy_score,
        order_type,
        limit_price,
        sl_pips,
        lot,
    )


def run_backtest(df: pd.DataFrame) -> BacktestMetrics:
    log.info("Starting backtest on %s bars...", len(df))
    sim = build_fuzzy_system()
    orders: List[Order] = []
    cb = CircuitBreaker()
    metrics = BacktestMetrics(ACCOUNT_BALANCE)
    garch_history = df["garch_forecast"] if "garch_forecast" in df.columns else pd.Series(dtype=float)

    trailing_lot_state: Optional[TrailingLotState] = None
    session_tuner: Optional[SessionTuner] = None
    if TRAILING_LOT_ENABLED:
        trailing_lot_state = TrailingLotState()
    if SESSION_TUNING_ENABLED:
        session_tuner = SessionTuner()

    for i, (_, row) in enumerate(df.iterrows()):
        if i < WARMUP_BARS:
            continue
        process_bar(
            i, row, df, sim, orders, cb, metrics, garch_history.iloc[:i],
            trailing_lot_state=trailing_lot_state,
            session_tuner=session_tuner,
        )

    last_close = float(df["close"].iloc[-1])
    for order in orders:
        if order.status == "FILLED" and order.fill_price is not None:
            if order.order_type == "BUY_LIMIT":
                order.pnl = round((last_close - order.fill_price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
            else:
                order.pnl = round((order.fill_price - last_close) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
            order.status = "CLOSED"
            metrics.record(order)
            log_order(order)
            log.info("Force-closed #%s at end of data | pnl=%.2f", order.order_id, order.pnl)

    metrics.print_report()
    return metrics


def _mt5_balance_or_default(default: float) -> float:
    mt5 = initialize_mt5()
    try:
        account = mt5.account_info()
        if account is None:
            return default
        return float(account.balance)
    finally:
        mt5.shutdown()


def is_market_open() -> bool:
    """Check if Forex market is open based on UTC time."""
    now_utc = datetime.utcnow()
    weekday = now_utc.weekday()
    current_time = now_utc.time()

    FRIDAY_CLOSE = dtime(21, 0)
    SATURDAY_START = dtime(0, 0)
    MONDAY_START = dtime(0, 0)
    MONDAY_OPEN = dtime(1, 0)
    FRIDAY_OPEN = dtime(1, 0)

    if weekday == 5:
        return False
    if weekday == 6:
        return current_time >= MONDAY_OPEN
    if weekday == 4:
        return current_time >= FRIDAY_OPEN and current_time < FRIDAY_CLOSE
    if weekday == 0:
        return current_time >= MONDAY_OPEN
    return current_time >= dtime(1, 0) and current_time < FRIDAY_CLOSE


def run_live_once(
    orders: List[Order],
    cb: CircuitBreaker,
    metrics: BacktestMetrics,
    trailing_lot_state: Optional[TrailingLotState] = None,
    profit_lock: Optional[ProfitLockManager] = None,
    session_tuner: Optional[SessionTuner] = None,
) -> None:
    log.info("LIVE mode: fetching MT5 data for %s %s", MT5_SYMBOL, MT5_TIMEFRAME)
    df = get_data(symbol=MT5_SYMBOL, timeframe=MT5_TIMEFRAME, bars=MT5_BARS, mode="live")
    df = calculate_all(df, compute_garch=COMPUTE_GARCH, garch_window=GARCH_WINDOW)

    if len(df) < 2:
        raise RuntimeError("Need at least two MT5 bars so the latest closed candle can be processed.")

    sim = build_fuzzy_system()
    garch_history = df["garch_forecast"] if "garch_forecast" in df.columns else pd.Series(dtype=float)

    latest_closed_idx = len(df) - 2
    existing_exposure = get_mt5_exposure_count(MT5_SYMBOL)

    def send_to_mt5(order: Order) -> dict:
        return place_mt5_limit_order(
            symbol=MT5_SYMBOL,
            order_type=order.order_type,
            limit_price=order.limit_price,
            sl=order.sl,
            tp=order.tp,
            lot=order.lot,
        )

    process_bar(
        bar_idx=latest_closed_idx,
        row=df.iloc[latest_closed_idx],
        df_full=df,
        sim=sim,
        orders=orders,
        cb=cb,
        metrics=metrics,
        garch_history=garch_history.iloc[:latest_closed_idx],
        external_open_order_count=existing_exposure,
        live_order_sender=send_to_mt5,
        black_swan_handler=lambda: cancel_mt5_pending_orders(MT5_SYMBOL),
        trailing_lot_state=trailing_lot_state,
        session_tuner=session_tuner,
        profit_lock=profit_lock,
    )


def main() -> None:
    setup_logging()
    init_trade_csv()

    log.info("=" * 55)
    log.info("  GoldTrader6 - Multi-Layer Adaptive Fuzzy System")
    log.info("  Mode: %s | Symbol: %s M5", MODE, MT5_SYMBOL)
    log.info("=" * 55)

    if MODE == "BACKTEST":
        df = get_data(path=CSV_PATH, mode="csv")
        df = calculate_all(df, compute_garch=COMPUTE_GARCH, garch_window=GARCH_WINDOW)
        run_backtest(df)
    elif MODE == "LIVE":
        state_manager = get_state_manager() if STATE_PERSISTENCE_ENABLED else None
        orders: List[Order] = []
        cb = CircuitBreaker()
        metrics = BacktestMetrics(_mt5_balance_or_default(ACCOUNT_BALANCE))
        regime_history: List[str] = []

        # Initialize feature managers
        trailing_lot_state: Optional[TrailingLotState] = None
        profit_lock: Optional[ProfitLockManager] = None
        session_tuner: Optional[SessionTuner] = None
        near_fill_state: Optional[NearFillState] = None

        if TRAILING_LOT_ENABLED:
            trailing_lot_state = TrailingLotState()
        if PROFIT_LOCK_ENABLED:
            profit_lock = ProfitLockManager()
        if SESSION_TUNING_ENABLED:
            session_tuner = SessionTuner()
        if NEAR_FILL_ENABLED:
            near_fill_state = NearFillState()

        # Load persisted state if available
        if state_manager:
            schema = state_manager.load()
            if schema:
                state_manager.restore_circuit_breaker(cb, schema)
                for order_dict in schema.orders:
                    restored_order = Order(
                        order_id=order_dict["order_id"],
                        order_type=order_dict["order_type"],
                        limit_price=order_dict["limit_price"],
                        sl=order_dict["sl"],
                        tp=order_dict["tp"],
                        lot=order_dict["lot"],
                        placed_at_bar=order_dict["placed_at_bar"],
                        status=order_dict["status"],
                        fill_price=order_dict.get("fill_price"),
                        fill_bar=order_dict.get("fill_bar"),
                        current_sl=order_dict.get("current_sl"),
                        pnl=order_dict.get("pnl", 0.0),
                        regime=order_dict.get("regime", ""),
                        fuzzy_score=order_dict.get("fuzzy_score", 0.0),
                        mt5_ticket=order_dict.get("mt5_ticket"),
                    )
                    orders.append(restored_order)
                metrics.balance = schema.metrics.current_balance
                metrics.initial_balance = schema.metrics.initial_balance
                regime_history = schema.regime_history
                if trailing_lot_state and hasattr(schema.metrics, "consecutive_wins"):
                    trailing_lot_state.consecutive_wins = schema.metrics.consecutive_wins
                if profit_lock:
                    profit_lock.initial_balance = schema.metrics.initial_balance
                    profit_lock.peak_balance = schema.metrics.current_balance
                log.info(
                    f"Restored {len(orders)} orders from state. "
                    f"Balance=${metrics.balance:,.2f}, Circuit losses={cb.consecutive_losses}"
                )

        log.info("Starting LIVE loop. Press Ctrl+C to stop.")
        while True:
            try:
                if not is_market_open():
                    weekday = datetime.utcnow().weekday()
                    day_name = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][weekday]
                    log.warning("Market closed (%s). Sleeping 60s...", day_name)
                    time.sleep(60)
                    continue

                # --- Profit Lock check (before placing new orders) ---
                if profit_lock and PROFIT_LOCK_ENABLED and profit_lock.stop_triggered:
                    log.warning("Profit lock STOP triggered. Trading halted. Restart bot to reset.")
                    time.sleep(60)
                    continue

                run_live_once(
                    orders, cb, metrics,
                    trailing_lot_state=trailing_lot_state,
                    profit_lock=profit_lock,
                    session_tuner=session_tuner,
                )

                # --- Near-Fill check after each live iteration ---
                if NEAR_FILL_ENABLED and near_fill_state is not None:
                    # Fetch latest bar for ATR and price
                    latest_df = get_data(symbol=MT5_SYMBOL, timeframe=MT5_TIMEFRAME, bars=3, mode="live")
                    if len(latest_df) >= 2:
                        latest = latest_df.iloc[-2]
                        atr_val = float(latest.get("atr_14", 0.0))
                        atr_pips = atr_val / PIP_SIZE if PIP_SIZE > 0 else 0.0
                        cur_price = float(latest["close"])
                        current_bar = len(latest_df) - 2
                        cancelled = check_near_fill_orders(
                            orders, cur_price, atr_pips, current_bar, near_fill_state
                        )
                        if cancelled:
                            log.info("Near-fill: cancelled %d stale pending orders", len(cancelled))

                # --- Profit Lock update (check after run to get updated balance) ---
                if profit_lock and PROFIT_LOCK_ENABLED:
                    # Approximate equity = balance (open P&L not tracked separately here)
                    lock_status = profit_lock.check(metrics.balance, metrics.balance)
                    if lock_status == "locked":
                        log.info("Profit lock active: risk reduced to %.2f%%", PROFIT_LOCK_RISK_PERCENT)

                # Save state after each iteration
                if state_manager:
                    state_manager.save(
                        orders=orders,
                        circuit_breaker=cb,
                        metrics=metrics,
                        last_bar_index=len(orders) and orders[-1].placed_at_bar or 0,
                        last_regime=orders[-1].regime if orders else "",
                        regime_history=regime_history[-100:],
                    )
            except KeyboardInterrupt:
                log.info("Stop signal received. Shutting down...")
                if state_manager:
                    state_manager.save(
                        orders=orders,
                        circuit_breaker=cb,
                        metrics=metrics,
                        last_bar_index=0,
                        last_regime="",
                        regime_history=regime_history[-100:],
                    )
                    log.info("State saved before exit.")
                break
            except Exception as e:
                log.error("Error in live loop: %s", e)

            time.sleep(30)
    else:
        raise ValueError(f"Unknown MODE={MODE}. Use BACKTEST or LIVE.")


if __name__ == "__main__":
    main()
