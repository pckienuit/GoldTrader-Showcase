"""
StateMachine — Bot FSM with 6 states.

States: STARTING → RUNNING → MANAGE_ONLY / DISCONNECTED / EMERGENCY_CLOSE → STOPPED
        DISCONNECTED → RECONNECTING → RUNNING / EMERGENCY_CLOSE / MANAGE_ONLY

Key rules:
  - DISCONNECTED: NO MT5 calls (impossible). Let server-side SL/TP protect.
  - EMERGENCY_CLOSE: close positions then → STOPPED.
  - MANAGE_ONLY: trail only, no new trades. Auto-recover after cooldown.
"""

from __future__ import annotations

import logging
import time
from enum import Enum, auto
from dataclasses import dataclass, field

from config import (
    CONSECUTIVE_LOSS_STATE_TRIGGER,
    CONSECUTIVE_LOSS_COOLDOWN_S,
    DD_EMERGENCY_PCT,
    DD_HIGH_PCT,
    DAILY_LOSS_LIMIT_PCT,
)

logger = logging.getLogger(__name__)


class BotState(Enum):
    STARTING        = auto()
    RUNNING         = auto()
    MANAGE_ONLY     = auto()
    DISCONNECTED    = auto()
    RECONNECTING    = auto()
    EMERGENCY_CLOSE = auto()
    STOPPED         = auto()


@dataclass
class StateMachine:
    state: BotState = BotState.STARTING

    # Stats
    consecutive_losses:   int   = 0
    daily_loss_pct:       float = 0.0
    drawdown_pct:         float = 0.0  # from equity peak
    equity_peak:          float = 0.0

    # Cooldown tracking
    _manage_only_since:   float = field(default_factory=time.time, repr=False)
    _manage_only_reason:  str   = field(default="", repr=False)

    # ── Transition helpers ────────────────────────────────────────────────────

    def start(self) -> None:
        """Call after startup validation passes."""
        self.state = BotState.RUNNING
        logger.info("StateMachine: STARTING → RUNNING")

    def fail_startup(self) -> None:
        self.state = BotState.STOPPED
        logger.critical("StateMachine: STARTING → STOPPED (validation failed)")

    def on_trade_result(self, pnl: float, balance: float) -> None:
        """Update stats after a trade closes. Triggers circuit breakers."""
        if pnl < 0:
            self.consecutive_losses += 1
        else:
            self.consecutive_losses = 0

        # Update equity peak
        self.equity_peak = max(self.equity_peak, balance)

        # Drawdown from peak
        if self.equity_peak > 0:
            self.drawdown_pct = (self.equity_peak - balance) / self.equity_peak

        # Daily loss (caller must accumulate daily_loss_pct externally or here)
        logger.debug(
            "StateMachine: trade pnl=%.2f consecutive_losses=%d dd=%.2f%%",
            pnl, self.consecutive_losses, self.drawdown_pct * 100,
        )
        self._apply_circuit_breakers()

    def on_daily_loss(self, daily_loss_pct: float) -> None:
        """Set daily loss pct (called by main loop at each cycle)."""
        self.daily_loss_pct = daily_loss_pct
        self._apply_circuit_breakers()

    def _apply_circuit_breakers(self) -> None:
        if self.state in (BotState.STOPPED, BotState.STARTING):
            return

        # DD > 12% → EMERGENCY
        if self.drawdown_pct >= DD_EMERGENCY_PCT:
            if self.state != BotState.EMERGENCY_CLOSE:
                logger.critical(
                    "EMERGENCY_CLOSE: DD=%.1f%% >= %.0f%%",
                    self.drawdown_pct * 100, DD_EMERGENCY_PCT * 100,
                )
                self.state = BotState.EMERGENCY_CLOSE
            return

        # Daily loss > 3% → MANAGE_ONLY
        if self.daily_loss_pct >= DAILY_LOSS_LIMIT_PCT:
            if self.state not in (BotState.MANAGE_ONLY, BotState.EMERGENCY_CLOSE):
                self._enter_manage_only("Daily loss limit")
            return

        # 5 consecutive losses → MANAGE_ONLY 1h
        if self.consecutive_losses >= CONSECUTIVE_LOSS_STATE_TRIGGER:
            if self.state not in (BotState.MANAGE_ONLY, BotState.EMERGENCY_CLOSE):
                self._enter_manage_only(
                    f"{self.consecutive_losses} consecutive losses"
                )

    def _enter_manage_only(self, reason: str) -> None:
        logger.warning("MANAGE_ONLY: %s", reason)
        self.state = BotState.MANAGE_ONLY
        self._manage_only_since = time.time()
        self._manage_only_reason = reason

    def on_disconnected(self) -> None:
        """MT5 lost. Do NOT attempt MT5 calls in this state."""
        if self.state not in (BotState.STOPPED, BotState.EMERGENCY_CLOSE):
            logger.warning("StateMachine → DISCONNECTED")
            self.state = BotState.DISCONNECTED

    def on_reconnected(self, current_equity: float) -> None:
        """MT5 restored. Check DD before resuming."""
        if self.state != BotState.DISCONNECTED:
            return
        self.state = BotState.RECONNECTING
        logger.info("StateMachine: DISCONNECTED → RECONNECTING, equity=%.2f", current_equity)
        self._check_reconnect_dd(current_equity)

    def _check_reconnect_dd(self, equity: float) -> None:
        if self.equity_peak > 0:
            offline_dd = (self.equity_peak - equity) / self.equity_peak
        else:
            offline_dd = 0.0

        if offline_dd >= DD_EMERGENCY_PCT:
            logger.critical(
                "RECONNECTING→EMERGENCY_CLOSE: offline DD=%.1f%%", offline_dd * 100
            )
            self.state = BotState.EMERGENCY_CLOSE
        elif offline_dd >= DD_HIGH_PCT:
            self._enter_manage_only(
                f"Offline DD {offline_dd*100:.1f}% (near limit)"
            )
        else:
            self.state = BotState.RUNNING
            logger.info("StateMachine: RECONNECTING → RUNNING")

    def on_emergency_closed(self) -> None:
        """All positions closed. Go to STOPPED."""
        self.state = BotState.STOPPED
        logger.info("StateMachine: EMERGENCY_CLOSE → STOPPED")

    def check_auto_recovery(self) -> None:
        """
        Check if MANAGE_ONLY cooldown has elapsed.
        Only recovers if triggered by consecutive losses (1h cooldown).
        Daily-loss MANAGE_ONLY persists until new day (caller resets daily_loss_pct).
        """
        if self.state != BotState.MANAGE_ONLY:
            return
        if "consecutive" not in self._manage_only_reason:
            return  # Daily-loss: don't auto-recover

        elapsed = time.time() - self._manage_only_since
        if elapsed >= CONSECUTIVE_LOSS_COOLDOWN_S:
            logger.info(
                "StateMachine: MANAGE_ONLY → RUNNING (cooldown %.0fs elapsed)", elapsed
            )
            self.state = BotState.RUNNING
            self.consecutive_losses = 0

    def reset_daily_stats(self) -> None:
        """Call at midnight / new trading day."""
        self.daily_loss_pct = 0.0
        if self.state == BotState.MANAGE_ONLY and "Daily loss" in self._manage_only_reason:
            logger.info("StateMachine: MANAGE_ONLY → RUNNING (new day)")
            self.state = BotState.RUNNING

    # ── Permission queries ────────────────────────────────────────────────────

    def can_open_new(self) -> bool:
        return self.state == BotState.RUNNING

    def can_manage_existing(self) -> bool:
        return self.state in (BotState.RUNNING, BotState.MANAGE_ONLY)

    def should_close_all(self) -> bool:
        return self.state == BotState.EMERGENCY_CLOSE

    def is_mt5_usable(self) -> bool:
        return self.state not in (BotState.DISCONNECTED, BotState.STOPPED, BotState.STARTING)
