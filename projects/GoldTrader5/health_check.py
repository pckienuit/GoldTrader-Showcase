"""
HealthCheck — MT5 connection and tick freshness monitor.

Heartbeat approach: tracks when a NEW tick appears (time_msc changes).
NO time-offset calculations (avoids weekend time-bomb).
All MT5 calls go through mt5_call_with_timeout().
"""

from __future__ import annotations

import logging
import time

from config import SYMBOL, TICK_STALE_TIMEOUT_S, MT5_CALL_TIMEOUT_S
from utils import mt5_call_with_timeout

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover
    mt5 = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


class HealthCheck:
    """
    Runs three sequential checks. Short-circuits on first failure.
    Should be called at the start of every signal cycle (main thread only).
    """

    def __init__(self, symbol: str = SYMBOL,
                 stale_timeout_s: float = TICK_STALE_TIMEOUT_S):
        self.symbol = symbol
        self.stale_timeout_s = stale_timeout_s
        self._last_tick_msc: int = 0
        self._last_local_time: float = time.time()

    def run_all(self) -> tuple[bool, str]:
        """
        Run all checks in order. Return (ok, reason) where ok=False means unhealthy.
        Short-circuits on first failure.
        """
        for check in [self._check_mt5_connected, self._check_tick_fresh, self._check_equity]:
            ok, reason = check()
            if not ok:
                return False, reason
        return True, ""

    def _check_mt5_connected(self) -> tuple[bool, str]:
        term = mt5_call_with_timeout(
            mt5.terminal_info,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )
        if term is None:
            return False, "MT5 terminal_info returned None"
        if not term.connected:
            return False, "MT5 terminal disconnected"
        return True, ""

    def _check_tick_fresh(self) -> tuple[bool, str]:
        """
        Heartbeat: reset timer when tick.time_msc changes.
        Fail if no new tick for > stale_timeout_s seconds.
        """
        tick = mt5_call_with_timeout(
            mt5.symbol_info_tick,
            self.symbol,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )
        if tick is None:
            return False, f"No tick for {self.symbol}"

        if tick.time_msc != self._last_tick_msc:
            # New tick arrived — reset heartbeat
            self._last_tick_msc = tick.time_msc
            self._last_local_time = time.time()
            return True, ""

        # No new tick — measure by local clock
        age = time.time() - self._last_local_time
        if age > self.stale_timeout_s:
            return False, f"Tick stalled {age:.0f}s (symbol={self.symbol})"

        return True, ""

    def _check_equity(self) -> tuple[bool, str]:
        """Verify account equity is accessible and positive."""
        acc = mt5_call_with_timeout(
            mt5.account_info,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )
        if acc is None:
            return False, "account_info returned None"
        if acc.equity <= 0:
            return False, f"Equity non-positive: {acc.equity}"
        return True, ""

    # ── Testability helpers ───────────────────────────────────────────────────

    def force_tick_seen(self, time_msc: int) -> None:
        """Test helper: simulate a tick arriving."""
        self._last_tick_msc = time_msc
        self._last_local_time = time.time()

    def age_heartbeat(self, seconds: float) -> None:
        """Test helper: simulate N seconds of no new tick."""
        self._last_local_time -= seconds
