"""
MS-FQTS Main Loop — v1.2
Macro-Structural Fuzzy Quant System - Orchestrator.

Threads:
    Main thread  — Signal loop  (every 1 hour)
    Trailing thread — Trailing/Breakeven loop (every 5 minutes, independent)
"""
import logging
import sys
import threading
import time
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler

import MetaTrader5 as mt5

import config
from data_fetcher import DataFetcher
from quant_math import QuantMathEngine
from fuzzy_brain import FuzzyBrain
from risk_manager import RiskManager
from mt5_execution import MT5Execution
from position_manager import PositionManager


def setup_logging():
    """Configure rotating file + console logging."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, config.LOG_LEVEL, logging.INFO))

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)-8s | %(name)-20s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = RotatingFileHandler(
        config.LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    root.addHandler(ch)


logger = logging.getLogger("MS-FQTS")


# ─── Shared State (thread-safe) ──────────────────────────────────────────────

class SharedIndicators:
    """
    Thread-safe container for the latest fuzzy indicators.
    Trailing thread reads this; main loop writes after each cycle.
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._data = {
            "ensemble_vol": 0.005,
            "confidence": 0.5,
            "ready": False,
        }

    def update(self, ensemble_vol: float, confidence: float):
        with self._lock:
            self._data["ensemble_vol"] = ensemble_vol
            self._data["confidence"] = confidence
            self._data["ready"] = True

    def get(self) -> dict:
        with self._lock:
            return self._data.copy()


def _current_position_tickets(magic: int, symbol: str) -> set:
    """Return set of open ticket IDs for this bot."""
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return set()
    return {p.ticket for p in positions if p.magic == magic}


# ─── Main Loop Class ─────────────────────────────────────────────────────────

class MainLoop:
    """
    Orchestrates two independent loops:
        1. Signal loop  (hourly): Data → Math → Fuzzy → Risk → Execute
        2. Trailing loop (5-min): Breakeven + Trailing Stop management
    """

    def __init__(self):
        self.data = DataFetcher()
        self.math = QuantMathEngine()
        self.brain = FuzzyBrain()
        self.risk = RiskManager()
        self.executor = MT5Execution()
        self.pos_manager = PositionManager()
        self.indicators = SharedIndicators()

        self._connected = False
        self._cycle_count = 0
        self._stop_event = threading.Event()
        self._peak_balance = 0.0  # P0: drawdown circuit breaker
        self._dd_halted = False   # True when DD exceeds MAX_DRAWDOWN_PCT

    # ─── MT5 Connection ──────────────────────────────────────────────

    def ensure_connection(self) -> bool:
        """Connect/reconnect to MT5."""
        if self._connected:
            if mt5.account_info() is not None:
                return True
            logger.warning("MT5 connection lost, reconnecting...")
            mt5.shutdown()
            self._connected = False

        self._connected = self.data.connect_mt5()
        return self._connected

    # ─── Helpers ─────────────────────────────────────────────────────

    @staticmethod
    def scale_tail_risk(semi_dev: float) -> float:
        return min(semi_dev * 500, 5.0)

    # ─── Trailing Thread ─────────────────────────────────────────────

    def _trailing_loop(self):
        """
        Runs in a daemon thread every TRAILING_INTERVAL_SECONDS (default 5 min).
        Reads latest indicators from SharedIndicators, then manages all positions.
        """
        logger.info(
            "🧵 Trailing thread started (interval=%ds)",
            config.TRAILING_INTERVAL_SECONDS,
        )

        while not self._stop_event.is_set():
            try:
                state = self.indicators.get()

                if not state["ready"]:
                    logger.debug("Trailing thread: waiting for first main cycle...")
                else:
                    # Verify MT5 is connected (trailing thread doesn't reconnect itself)
                    if mt5.account_info() is not None:
                        self.pos_manager.manage_all(
                            ensemble_vol=state["ensemble_vol"],
                            confidence=state["confidence"],
                        )
                    else:
                        logger.warning("Trailing thread: MT5 not connected, skipping")

            except Exception as e:
                logger.error("Trailing thread error: %s", e)
                logger.debug(traceback.format_exc())

            # Sleep in small increments so stop_event is responsive
            for _ in range(config.TRAILING_INTERVAL_SECONDS):
                if self._stop_event.is_set():
                    break
                time.sleep(1)

        logger.info("🧵 Trailing thread stopped")

    # ─── Signal Cycle ────────────────────────────────────────────────

    def run_cycle(self):
        """Execute one full signal cycle (hourly)."""
        self._cycle_count += 1
        logger.info("=" * 70)
        logger.info(
            "CYCLE #%d | %s",
            self._cycle_count,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        logger.info("=" * 70)

        if not self.ensure_connection():
            logger.error("MT5 not connected, skipping cycle")
            return

        # ─── Step 1: Expiration Check ─────────────────────────────────
        if self.executor.check_expiration():
            logger.warning("⚠️ Near contract expiry! Force closing all positions.")
            self.executor.close_all_positions()
            return

        # ─── Step 2: Fetch Data ───────────────────────────────────────
        df = self.data.fetch_ohlcv(bars=200)
        if df.empty:
            logger.error("No OHLCV data, skipping cycle")
            return

        term_structure = self.data.get_term_structure()
        real_rates = self.data.fetch_real_rates()

        # ─── Step 3: Quant Indicators ─────────────────────────────────
        indicators = self.math.compute_all(df)

        semi_dev = indicators["semi_deviation"]
        ensemble_vol = indicators["ensemble_volatility"]
        obv_flow = indicators["obv_flow_score"]
        tail_risk = self.scale_tail_risk(semi_dev)

        # ─── Step 4: Fuzzy Inference ──────────────────────────────────
        fuzzy_result = self.brain.evaluate(
            term_structure=term_structure,
            real_rates=real_rates,
            obv_flow=obv_flow,
            tail_risk=tail_risk,
        )

        z_star = fuzzy_result["z_star"]
        direction = fuzzy_result["direction"]
        confidence = fuzzy_result["confidence"]

        # ─── Step 4.5: Publish indicators for trailing thread ─────────
        self.indicators.update(ensemble_vol=ensemble_vol, confidence=confidence)

        # ─── Step 4.6: Confidence Gate (P0 fix) ──────────────────────
        if confidence < config.MIN_CONFIDENCE:
            logger.warning(
                "⛔ CONFIDENCE GATE | Conf=%.1f%% < min %.0f%% → trade skipped",
                confidence * 100, config.MIN_CONFIDENCE * 100,
            )
            direction = "FLAT"  # Override to FLAT so executor won't open position

        # ─── Step 5: Risk Management ──────────────────────────────────
        account = mt5.account_info()
        if account is None:
            logger.error("Cannot fetch account info")
            return

        balance = account.balance

        # ─── Step 5.1: Drawdown Circuit Breaker (P0 fix) ─────────────
        if balance > self._peak_balance:
            self._peak_balance = balance
            if self._dd_halted:
                logger.info("🟢 Drawdown recovered, peak updated to $%.2f", balance)
                self._dd_halted = False

        if self._peak_balance > 0:
            current_dd = (self._peak_balance - balance) / self._peak_balance
            if current_dd >= config.MAX_DRAWDOWN_PCT:
                if not self._dd_halted:
                    logger.warning(
                        "🛑 CIRCUIT BREAKER | DD=%.1f%% (peak=$%.2f, now=$%.2f) "
                        "≥ limit %.0f%% → new trades HALTED",
                        current_dd * 100, self._peak_balance, balance,
                        config.MAX_DRAWDOWN_PCT * 100,
                    )
                    self._dd_halted = True
                # Still manage existing positions, just don't open new ones
                direction = "FLAT"

        risk_result = self.risk.calculate_all(
            balance=balance,
            ensemble_vol=ensemble_vol,
            confidence=confidence,
            df=df,
        )

        sl_dist = risk_result["sl_distance"]
        tp_dist = risk_result["tp_distance"]
        lot = risk_result["lot_size"]
        rr_ratio = risk_result["rr_ratio"]

        # ─── Step 6: Execute Signal ───────────────────────────────────
        logger.info("─" * 50)
        logger.info(
            "DECISION | Z*=%.2f | Dir=%s | Conf=%.1f%% | "
            "Lot=%.2f | SL=%.2f | TP=%.2f | R:R=%.1f:1",
            z_star, direction, confidence * 100, lot, sl_dist, tp_dist, rr_ratio,
        )
        logger.info("─" * 50)

        self.executor.execute_signal(
            direction=direction,
            lot=lot,
            sl_distance=sl_dist,
            tp_distance=tp_dist,
        )

        # ─── Step 7: Account Summary ──────────────────────────────────
        account = mt5.account_info()
        if account:
            positions = self.executor.get_positions()
            logger.info(
                "ACCOUNT | Balance=%.2f | Equity=%.2f | Margin=%.2f | "
                "Free=%.2f | Positions=%d",
                account.balance, account.equity, account.margin,
                account.margin_free, len(positions),
            )

    def _interruptible_wait(self, snapshot_tickets: set) -> str:
        """
        Wait up to LOOP_INTERVAL_SECONDS but wake up early if:
          - A position disappears (SL/TP hit)   → return 'sl_hit'
          - stop_event is set (shutdown)         → return 'stop'
          - Full time elapsed                    → return 'timeout'

        Polls every POSITION_POLL_SECONDS (default 30s).
        """
        elapsed = 0
        poll = config.POSITION_POLL_SECONDS

        while elapsed < config.LOOP_INTERVAL_SECONDS:
            if self._stop_event.is_set():
                return "stop"

            time.sleep(min(poll, config.LOOP_INTERVAL_SECONDS - elapsed))
            elapsed += poll

            # Check if any position was closed by MT5 (SL/TP hit)
            if snapshot_tickets and mt5.account_info() is not None:
                current = _current_position_tickets(
                    config.MAGIC_NUMBER, config.SYMBOL
                )
                closed = snapshot_tickets - current
                if closed:
                    logger.info(
                        "🔔 Position(s) closed by MT5 (SL/TP hit): tickets=%s "
                        "→ starting new cycle immediately!",
                        closed,
                    )
                    return "sl_hit"

        return "timeout"

    # ─── Start ───────────────────────────────────────────────────────

    def start(self):
        """Launch trailing thread then run main signal loop."""
        logger.info("╔══════════════════════════════════════════════════╗")
        logger.info("║   MS-FQTS: Macro-Structural Fuzzy Quant System  ║")
        logger.info("║   Gold Futures Trading Bot v1.2                 ║")
        logger.info("║   Symbol: %-38s ║", config.SYMBOL)
        logger.info("║   Mode:   %-38s ║", "LIVE" if not config.DRY_RUN else "DRY RUN")
        logger.info("║   Signal loop : every %4d min               ║",
                    config.LOOP_INTERVAL_SECONDS // 60)
        logger.info("║   Trailing loop: every %4d min               ║",
                    config.TRAILING_INTERVAL_SECONDS // 60)
        logger.info("║   Position poll: every %4d sec               ║",
                    config.POSITION_POLL_SECONDS)
        logger.info("╚══════════════════════════════════════════════════╝")

        trailing_thread = threading.Thread(
            target=self._trailing_loop,
            name="TrailingThread",
            daemon=True,
        )
        trailing_thread.start()

        try:
            while True:
                try:
                    self.run_cycle()
                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    logger.error("Cycle error: %s", e)
                    logger.debug(traceback.format_exc())
                    self._connected = False

                # Snapshot open positions right after the cycle
                snapshot = _current_position_tickets(
                    config.MAGIC_NUMBER, config.SYMBOL
                )

                reason = self._interruptible_wait(snapshot)

                if reason == "stop":
                    break
                elif reason == "sl_hit":
                    logger.info("↩️  Re-entering signal cycle (SL/TP triggered)")
                else:
                    logger.info(
                        "⏰ %d min elapsed → starting next cycle",
                        config.LOOP_INTERVAL_SECONDS // 60,
                    )

        except KeyboardInterrupt:
            logger.info("Shutting down (Ctrl+C)...")
        finally:
            self._stop_event.set()
            trailing_thread.join(timeout=5)
            mt5.shutdown()
            logger.info("MT5 shutdown. MS-FQTS terminated.")



if __name__ == "__main__":
    setup_logging()
    bot = MainLoop()
    bot.start()
