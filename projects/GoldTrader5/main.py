"""
GoldTrader5 — Main Orchestrator.

Single-threaded MT5 loop:
  - Trailing: every 2 seconds
  - Signal: every M30 candle close (candle-sync, dedup)
  - Health: every cycle

Signal Pipeline (14 steps — see implementation_plan.md §8):
  1. STATE CHECK   2. HEALTH CHECK  3. NEWS CHECK  4. FETCH OHLCV
  5. QUANT MATH    6. TICK QUALITY  7. FUZZY BRAIN 8. CLUSTER
  9. MACRO GATE   10. VETO FILTER  11. DECISION   12. RISK SIZING
 13. EXECUTE      14. LOG

ThreadModel:
  Main  → MT5 calls (sequential, timeout-wrapped)
  Daemon → HTTP only (news + macro)
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

# ── Project imports ──────────────────────────────────────────────────────────
from config import (
    SYMBOL, DRY_RUN, LOG_LEVEL,
    LOOP_SLEEP_S, TRAILING_INTERVAL_S, CANDLE_SYNC_BUFFER_S,
    MIN_FUZZY_CONFIDENCE, MIN_CLUSTER_SCORE,
    SL_ATR_MULTIPLIER, TP_RR_MIN, TP_RR_MAX,
    STRONG_CLUSTER_MIN_HITS,
    KILL_WR_THRESHOLD, KILL_PF_THRESHOLD, KILL_MIN_TRADES,
    MT5_CALL_TIMEOUT_S,
)
from account_adapter import AccountAdapter
from data_fetcher import DataFetcher
from quant_math import compute_fuzzy_inputs, compute_cluster_inputs, atr
from fuzzy_brain import infer_from_dict as fuzzy_infer
from cluster_engine import infer_from_dict as cluster_infer, is_strong_cluster
from veto_filter import VetoFilter
from health_check import HealthCheck
from news_filter import NewsFilter
from state_machine import StateMachine, BotState
from risk_manager import RiskManager
from mt5_execution import MT5Execution, OrderResult
from position_manager import PositionManager, ManagedPosition
from trade_logger import TradeLogger
from http_daemon import HttpDaemon, MacroGate
from utils import mt5_call_with_timeout, get_session

try:
    import MetaTrader5 as mt5
except ImportError:
    mt5 = None  # type: ignore

# ─── Logging setup ────────────────────────────────────────────────────────────

os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("main")


# ─── Kill switch stats tracker ────────────────────────────────────────────────

class LiveStats:
    """Track win rate and profit factor for kill-switch evaluation."""

    def __init__(self):
        self.total_trades = 0
        self.winning_trades = 0
        self.gross_profit = 0.0
        self.gross_loss = 0.0
        self.daily_pnl = 0.0
        self.daily_start_balance = 0.0

    def record_trade(self, pnl: float) -> None:
        self.total_trades += 1
        self.daily_pnl += pnl
        if pnl > 0:
            self.winning_trades += 1
            self.gross_profit += pnl
        else:
            self.gross_loss += abs(pnl)

    @property
    def win_rate(self) -> float:
        return self.winning_trades / self.total_trades if self.total_trades > 0 else 0.5

    @property
    def profit_factor(self) -> float:
        return self.gross_profit / self.gross_loss if self.gross_loss > 0 else 1.0

    @property
    def daily_loss_pct(self) -> float:
        if self.daily_start_balance <= 0:
            return 0.0
        loss = max(0.0, -self.daily_pnl)
        return loss / self.daily_start_balance

    def reset_daily(self, balance: float) -> None:
        self.daily_pnl = 0.0
        self.daily_start_balance = balance


# ─── Main Bot ─────────────────────────────────────────────────────────────────

class GoldTrader5:
    """
    Main bot orchestrator.
    Instantiate → run(). Handles graceful shutdown on SIGINT/SIGTERM.
    """

    def __init__(self):
        # Core components
        self.adapter   = AccountAdapter(SYMBOL)
        self.data      = DataFetcher(SYMBOL)
        self.state     = StateMachine()
        self.health    = HealthCheck(SYMBOL)
        self.news      = NewsFilter()
        self.macro     = MacroGate()
        self.veto      = VetoFilter()
        self.risk      = RiskManager(self.adapter)
        self.execution = MT5Execution(self.adapter, SYMBOL)
        self.pm        = PositionManager(self.execution, self.adapter)
        self.logger_t  = TradeLogger()
        self.daemon    = HttpDaemon(self.news, self.macro)
        self.stats     = LiveStats()

        # Loop state
        self._last_trail:    float = 0.0
        self._last_signal:   float = 0.0
        self._last_day:      int   = -1

        # Active position (max 1)
        self._position: Optional[ManagedPosition] = None

        # Graceful shutdown
        signal.signal(signal.SIGINT,  self._handle_shutdown)
        signal.signal(signal.SIGTERM, self._handle_shutdown)
        self._shutdown_requested = False

    # ── Startup ───────────────────────────────────────────────────────────────

    def run(self) -> None:
        logger.info("=" * 60)
        logger.info("GoldTrader5 starting — DRY_RUN=%s, SYMBOL=%s", DRY_RUN, SYMBOL)

        if not self._mt5_init():
            return

        self.adapter.validate_at_startup()
        self.state.start()
        self.state.equity_peak = self._get_balance()

        self.daemon.start()
        logger.info("HttpDaemon started — waiting for news calendar...")

        # Give daemon 3s head-start for first calendar fetch
        time.sleep(3)

        self._main_loop()
        self._shutdown()

    def _mt5_init(self) -> bool:
        if not mt5.initialize(
            login=int(os.getenv("MT5_LOGIN", "0")),
            password=os.getenv("MT5_PASSWORD", ""),
            server=os.getenv("MT5_SERVER", ""),
        ):
            logger.critical("MT5 initialize() failed: %s", mt5.last_error())
            self.state.fail_startup()
            return False
        logger.info("MT5 connected: %s", mt5.terminal_info().company)
        return True

    # ── Main loop ─────────────────────────────────────────────────────────────

    def _main_loop(self) -> None:
        logger.info("Main loop started")

        while (self.state.state != BotState.STOPPED
               and not self._shutdown_requested):
            now = time.time()

            # ── Day rollover ─────────────────────────────────────────────────
            self._check_day_rollover()

            # ── Auto-recovery ────────────────────────────────────────────────
            self.state.check_auto_recovery()

            # ── Emergency close ──────────────────────────────────────────────
            if self.state.should_close_all():
                self._emergency_close_all()
                break

            # ── Reconnect check ──────────────────────────────────────────────
            if self.state.state == BotState.DISCONNECTED:
                self._attempt_reconnect()
                time.sleep(LOOP_SLEEP_S)
                continue

            # ── Trailing (every 2s, any connectable state) ───────────────────
            if (now - self._last_trail >= TRAILING_INTERVAL_S
                    and self.state.can_manage_existing()
                    and self._position is not None):
                self._run_trailing()
                self._last_trail = now

            # ── Signal (M30 candle sync) ─────────────────────────────────────
            if (self._is_m30_candle_just_closed(now)
                    and self.state.can_open_new()):
                self._run_signal_cycle()
                self._last_signal = self._last_m30_boundary(now)

            # ── Kill-switch ──────────────────────────────────────────────────
            self._check_kill_switch()

            time.sleep(LOOP_SLEEP_S)

    # ── M30 timing ───────────────────────────────────────────────────────────

    def _next_m30_boundary(self) -> float:
        dt = datetime.utcnow()
        if dt.minute < 30:
            b = dt.replace(minute=30, second=0, microsecond=0)
        else:
            b = (dt + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        return b.timestamp()

    def _last_m30_boundary(self, now: float) -> float:
        """Return the most recent M30 boundary before now."""
        dt = datetime.utcfromtimestamp(now)
        if dt.minute >= 30:
            b = dt.replace(minute=30, second=0, microsecond=0)
        else:
            b = dt.replace(minute=0, second=0, microsecond=0)
        return b.timestamp()

    def _is_m30_candle_just_closed(self, now: float) -> bool:
        """True if we've just passed a M30 boundary (with buffer) and haven't fired yet."""
        boundary = self._last_m30_boundary(now)
        return (now >= boundary + CANDLE_SYNC_BUFFER_S
                and self._last_signal < boundary)

    # ── Signal cycle (14 steps) ───────────────────────────────────────────────

    def _run_signal_cycle(self) -> None:
        logger.debug("─── Signal cycle ───")

        # 1. STATE CHECK — already guarded by caller

        # 2. HEALTH CHECK
        ok, reason = self.health.run_all()
        if not ok:
            logger.warning("Health check failed: %s — skipping signal", reason)
            if "disconnect" in reason.lower() or "No tick" in reason:
                self.state.on_disconnected()
            return

        # 3. NEWS CHECK (read from RAM — instant, no HTTP)
        news_blocked, news_reason = self.news.is_blocked()
        if news_blocked:
            logger.info("News block: %s", news_reason)
            self._log_flat("NEWS", news_reason)
            return

        # 4. FETCH OHLCV
        data = self.data.fetch_multi_tf()
        if data is None:
            logger.warning("Data fetch failed — skipping signal")
            self._log_flat("DATA_FAIL", "fetch_multi_tf returned None")
            return

        df_m30 = data["M30"]
        df_h1  = data.get("H1", df_m30)  # fallback to M30 if H1 unavailable

        # DEDUP — same candle already processed?
        candle_time = df_m30.iloc[-1]["time"]
        if hasattr(self, "_last_processed_candle") and candle_time == self._last_processed_candle:
            return
        self._last_processed_candle = candle_time  # type: ignore[attr-defined]

        # 5. QUANT MATH — extract current spread for tick quality
        tick = mt5_call_with_timeout(
            mt5.symbol_info_tick, SYMBOL, timeout=MT5_CALL_TIMEOUT_S
        )
        current_spread = float(tick.ask - tick.bid) if tick else 20.0
        median_spread  = self.veto.tracker.get_threshold(
            get_session(datetime.utcnow().hour)
        ) / 2.0  # rough median from threshold

        # 5 + 6. QUANT MATH + TICK QUALITY
        fuzzy_inputs   = compute_fuzzy_inputs(df_m30, df_h1, current_spread, median_spread)
        cluster_inputs = compute_cluster_inputs(df_m30)

        # 7. FUZZY BRAIN
        fuzzy_score, fuzzy_conf = fuzzy_infer(fuzzy_inputs)

        # 8. CLUSTER
        cluster_result = cluster_infer(cluster_inputs)
        cluster_dir    = cluster_result.direction
        cluster_score  = cluster_result.score

        # 9. MACRO GATE
        macro_allowed = self.macro.allows_direction(cluster_dir)

        # 10. VETO FILTER — record + check
        hour_utc = datetime.utcnow().hour
        self.veto.record_spread(current_spread, hour_utc)
        veto_ok, veto_reason = self.veto.check(current_spread, hour_utc)

        # ── Decision gate ────────────────────────────────────────────────────
        skip_reason = ""
        decision = cluster_dir

        if not veto_ok:
            skip_reason = f"Veto: {veto_reason}"
        elif not macro_allowed:
            skip_reason = f"Macro: {self.macro.regime} blocks {cluster_dir}"
        elif fuzzy_conf < MIN_FUZZY_CONFIDENCE:
            skip_reason = f"Fuzzy conf {fuzzy_conf:.3f} < {MIN_FUZZY_CONFIDENCE}"
        elif abs(cluster_score) < MIN_CLUSTER_SCORE:
            skip_reason = f"Cluster score {cluster_score:.2f} < {MIN_CLUSTER_SCORE}"
        elif cluster_dir == "FLAT":
            skip_reason = "Cluster FLAT"

        if skip_reason:
            decision = "SKIP"
            logger.info("Signal SKIP: %s", skip_reason)
            self._log_signal_entry(
                candle_time, fuzzy_inputs, cluster_inputs,
                fuzzy_score, fuzzy_conf, cluster_dir, cluster_score,
                not veto_ok, news_blocked, macro_allowed, decision, skip_reason,
            )
            return

        # 11 + 12. DECISION + RISK SIZING
        # ATR for SL
        atr_arr   = atr(df_m30["high"], df_m30["low"], df_m30["close"])
        valid_atr = atr_arr[~__import__("numpy").isnan(atr_arr)]
        atr_value = float(valid_atr[-1]) if len(valid_atr) > 0 else 2.0

        sl_dist   = atr_value * SL_ATR_MULTIPLIER
        rr_ratio  = TP_RR_MIN + (TP_RR_MAX - TP_RR_MIN) * abs(cluster_score)

        balance   = self._get_balance()
        risk_dec  = self.risk.calculate(
            balance=balance,
            sl_price_dist=sl_dist,
            consecutive_losses=self.state.consecutive_losses,
            drawdown_pct=self.state.drawdown_pct,
            cluster_bullish_hits=cluster_result.bullish_hits,
            cluster_bearish_hits=cluster_result.bearish_hits,
        )

        if risk_dec.lot == 0.0:
            skip_reason = f"Risk: lot=0 ({risk_dec.reason})"
            logger.warning("Signal SKIP: %s", skip_reason)
            self._log_signal_entry(
                candle_time, fuzzy_inputs, cluster_inputs,
                fuzzy_score, fuzzy_conf, cluster_dir, cluster_score,
                not veto_ok, news_blocked, macro_allowed, "SKIP", skip_reason,
            )
            return

        # Log the valid signal
        self._log_signal_entry(
            candle_time, fuzzy_inputs, cluster_inputs,
            fuzzy_score, fuzzy_conf, cluster_dir, cluster_score,
            not veto_ok, news_blocked, macro_allowed, decision, "",
        )

        # 13. EXECUTE
        self._execute_trade(
            direction=cluster_dir,
            lot=risk_dec.lot,
            atr_value=atr_value,
            sl_dist=sl_dist,
            rr_ratio=rr_ratio,
            risk_pct=risk_dec.risk_pct,
            risk_tier=risk_dec.tier_name,
        )

    # ── Trade execution ───────────────────────────────────────────────────────

    def _execute_trade(
        self,
        direction: str,
        lot: float,
        atr_value: float,
        sl_dist: float,
        rr_ratio: float,
        risk_pct: float,
        risk_tier: str,
    ) -> None:
        # Close any opposing position first
        if self._position is not None:
            opp = "SHORT" if direction == "LONG" else "LONG"
            if self._position.direction == opp:
                logger.info("Closing opposing %s position", opp)
                self.execution.close_position(
                    self._position.ticket,
                    self._position.lot,
                    self._position.direction,
                )
                self._position = None

        # Get current price
        tick = mt5_call_with_timeout(
            mt5.symbol_info_tick, SYMBOL, timeout=MT5_CALL_TIMEOUT_S
        )
        if tick is None:
            logger.error("Cannot get tick for order — aborting")
            return

        entry = tick.ask if direction == "LONG" else tick.bid
        if direction == "LONG":
            sl = self.adapter.normalize_price(entry - sl_dist)
            tp = self.adapter.normalize_price(entry + sl_dist * rr_ratio)
        else:
            sl = self.adapter.normalize_price(entry + sl_dist)
            tp = self.adapter.normalize_price(entry - sl_dist * rr_ratio)

        # Validate SL distance
        ok, reason = self.adapter.validate_sl_distance(entry, sl)
        if not ok:
            logger.warning("SL validation failed: %s — aborting trade", reason)
            return

        result: OrderResult = self.execution.open_market(direction, lot, sl, tp)

        if result.success:
            self._position = self.pm.build_position(
                ticket=result.ticket,
                direction=direction,
                entry_price=entry,
                lot=lot,
                sl_price=sl,
                atr_value=atr_value,
            )
            self.logger_t.log_open(
                ticket=result.ticket,
                direction=direction,
                lot=lot,
                entry_price=entry,
                sl_price=sl,
                tp_price=tp,
                risk_pct=risk_pct,
                risk_tier=risk_tier,
                atr_value=atr_value,
                symbol_info_snapshot=self.adapter.snapshot(),
                dry_run=result.dry_run,
            )
        else:
            logger.error("Trade open failed: %s", result.message)

    # ── Trailing ─────────────────────────────────────────────────────────────

    def _run_trailing(self) -> None:
        if self._position is None:
            return

        tick = mt5_call_with_timeout(
            mt5.symbol_info_tick, SYMBOL, timeout=MT5_CALL_TIMEOUT_S
        )
        if tick is None:
            return

        price = tick.bid if self._position.direction == "LONG" else tick.ask
        self._position = self.pm.trail(self._position, price)

    # ── Emergency close ───────────────────────────────────────────────────────

    def _emergency_close_all(self) -> None:
        logger.critical("EMERGENCY_CLOSE: closing all positions")
        positions = self.execution.get_open_positions()
        for pos in positions:
            direction = "LONG" if pos.type == 0 else "SHORT"
            self.execution.close_position(pos.ticket, pos.volume, direction)
        self._position = None
        self.state.on_emergency_closed()
        self.logger_t.log_state("EMERGENCY_CLOSE", "STOPPED", "Positions closed")

    # ── Reconnect ────────────────────────────────────────────────────────────

    def _attempt_reconnect(self) -> None:
        tick = mt5_call_with_timeout(
            mt5.symbol_info_tick, SYMBOL, timeout=MT5_CALL_TIMEOUT_S
        )
        if tick is not None:
            acc = mt5_call_with_timeout(mt5.account_info, timeout=MT5_CALL_TIMEOUT_S)
            if acc is not None:
                logger.info("MT5 reconnected — equity=%.2f", acc.equity)
                self.state.on_reconnected(acc.equity)

    # ── Kill-switch ───────────────────────────────────────────────────────────

    def _check_kill_switch(self) -> None:
        if self.stats.total_trades < KILL_MIN_TRADES:
            return
        if self.stats.win_rate < KILL_WR_THRESHOLD:
            logger.critical(
                "KILL-SWITCH: live WR=%.1f%% < %.0f%% threshold after %d trades",
                self.stats.win_rate * 100, KILL_WR_THRESHOLD * 100,
                self.stats.total_trades,
            )
            self.state.state = BotState.STOPPED
        elif self.stats.profit_factor < KILL_PF_THRESHOLD:
            logger.critical(
                "KILL-SWITCH: live PF=%.2f < %.1f threshold after %d trades",
                self.stats.profit_factor, KILL_PF_THRESHOLD,
                self.stats.total_trades,
            )
            self.state.state = BotState.STOPPED

    # ── Day rollover ─────────────────────────────────────────────────────────

    def _check_day_rollover(self) -> None:
        today = datetime.utcnow().day
        if today != self._last_day and self._last_day != -1:
            self.state.reset_daily_stats()
            balance = self._get_balance()
            self.stats.reset_daily(balance)
            logger.info("Day rollover — daily stats reset, balance=%.2f", balance)
        self._last_day = today

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_balance(self) -> float:
        acc = mt5_call_with_timeout(mt5.account_info, timeout=MT5_CALL_TIMEOUT_S)
        return float(acc.balance) if acc else 0.0

    def _log_flat(self, reason_code: str, detail: str) -> None:
        """Quick log for skipped cycles with no indicators computed."""
        self.logger_t.log_signal(
            candle_time=datetime.utcnow().isoformat(),
            fuzzy_inputs={}, cluster_inputs={},
            fuzzy_score=0, fuzzy_conf=0,
            cluster_direction="FLAT", cluster_score=0,
            veto_blocked=False, news_blocked=False, macro_allowed=True,
            decision="SKIP", skip_reason=f"{reason_code}: {detail}",
        )

    def _log_signal_entry(
        self, candle_time, fuzzy_inputs, cluster_inputs,
        fuzzy_score, fuzzy_conf, cluster_dir, cluster_score,
        veto_blocked, news_blocked, macro_allowed, decision, skip_reason,
    ) -> None:
        self.logger_t.log_signal(
            candle_time=str(candle_time),
            fuzzy_inputs=fuzzy_inputs,
            cluster_inputs=cluster_inputs,
            fuzzy_score=fuzzy_score,
            fuzzy_conf=fuzzy_conf,
            cluster_direction=cluster_dir,
            cluster_score=cluster_score,
            veto_blocked=veto_blocked,
            news_blocked=news_blocked,
            macro_allowed=macro_allowed,
            decision=decision,
            skip_reason=skip_reason,
        )

    # ── Shutdown ─────────────────────────────────────────────────────────────

    def _handle_shutdown(self, signum, frame) -> None:
        logger.info("Shutdown signal received (%s)", signum)
        self._shutdown_requested = True

    def _shutdown(self) -> None:
        logger.info("Shutting down...")
        self.daemon.stop()

        balance = self._get_balance()
        self.logger_t.log_session_summary(
            total_trades=self.stats.total_trades,
            win_rate=self.stats.win_rate,
            profit_factor=self.stats.profit_factor,
            max_dd=self.state.drawdown_pct,
            balance=balance,
        )

        if mt5:
            mt5.shutdown()

        logger.info("GoldTrader5 stopped. Final balance: %.2f", balance)


# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    bot = GoldTrader5()
    bot.run()
