"""
HttpDaemon — Background daemon thread for HTTP-only I/O.

RULE: This thread NEVER calls MT5. Main thread NEVER calls HTTP.
Writes only immutable objects (tuple, str) → GIL atomic, no locks needed.
All requests.get() have mandatory timeout=HTTP_TIMEOUT_S.
Clean shutdown via stop() + join(timeout=5).
"""

from __future__ import annotations

import logging
import threading
import time

from config import HTTP_DAEMON_POLL_S, HTTP_TIMEOUT_S, MACRO_GATE_ENABLED
from news_filter import NewsFilter

logger = logging.getLogger(__name__)


class MacroGate:
    """
    Daily binary gate — filters direction by macro regime.
    Default DISABLED for M30 scalping (set MACRO_GATE_ENABLED=True for swing).

    Updated by HttpDaemon thread via FRED API (if enabled).
    Main thread reads _regime (str = immutable, GIL-safe).
    """
    ENABLED: bool = MACRO_GATE_ENABLED

    def __init__(self):
        self._regime: str = "NEUTRAL"   # "BULLISH" | "BEARISH" | "NEUTRAL"
        self._last_fetch: float = 0.0
        self._fetch_interval_s: float = 86400.0  # daily

    def needs_refresh(self) -> bool:
        if not self.ENABLED:
            return False
        return time.time() - self._last_fetch >= self._fetch_interval_s

    def _compute_regime(self, timeout: float = HTTP_TIMEOUT_S) -> str:
        """
        Fetch macro regime from FRED or similar.
        Returns "BULLISH" | "BEARISH" | "NEUTRAL".
        Placeholder — extend with real FRED logic when ENABLED.
        """
        # TODO: implement real FRED fetch when MACRO_GATE_ENABLED = True
        return "NEUTRAL"

    def allows_direction(self, direction: str) -> bool:
        """
        Returns True if macro regime permits this direction.
        When DISABLED always returns True (no macro filter).
        """
        if not self.ENABLED:
            return True
        if self._regime == "NEUTRAL":
            return True
        if self._regime == "BULLISH" and direction == "SHORT":
            return False
        if self._regime == "BEARISH" and direction == "LONG":
            return False
        return True

    @property
    def regime(self) -> str:
        return self._regime


class HttpDaemon:
    """
    Background daemon thread: fetches news calendar and macro regime.

    NEVER touches MT5 — HTTP only.
    Thread is daemon=True so Python exits cleanly even if stop() not called.
    """

    def __init__(self, news_filter: NewsFilter, macro_gate: MacroGate):
        self._nf = news_filter
        self._mg = macro_gate
        self._stop = False
        self._thread = threading.Thread(
            target=self._run,
            name="HttpDaemon",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()
        logger.info("HttpDaemon started")

    def stop(self) -> None:
        """Signal thread to stop and wait up to 5s for clean shutdown."""
        self._stop = True
        self._thread.join(timeout=5)
        if self._thread.is_alive():
            logger.warning("HttpDaemon did not stop within 5s (zombie risk low — daemon=True)")
        else:
            logger.info("HttpDaemon stopped cleanly")

    def _run(self) -> None:
        """Main daemon loop. Runs every HTTP_DAEMON_POLL_S seconds."""
        # Fetch immediately on startup
        self._fetch_news()
        self._fetch_macro()

        while not self._stop:
            # Interruptible sleep: check _stop every second
            for _ in range(int(HTTP_DAEMON_POLL_S)):
                if self._stop:
                    break
                time.sleep(1)

            if self._stop:
                break

            self._fetch_news()
            self._fetch_macro()

        logger.debug("HttpDaemon loop exited")

    def _fetch_news(self) -> None:
        """Fetch news calendar. Exceptions are caught and logged."""
        if not self._nf.needs_refresh():
            return
        try:
            self._nf.fetch_and_update(timeout=HTTP_TIMEOUT_S)
        except Exception as exc:
            logger.error("HttpDaemon news fetch failed: %s", exc)

    def _fetch_macro(self) -> None:
        """Fetch macro regime. Exceptions are caught and logged."""
        if not self._mg.needs_refresh():
            return
        try:
            regime = self._mg._compute_regime(timeout=HTTP_TIMEOUT_S)
            self._mg._regime = regime          # str = immutable, GIL atomic
            self._mg._last_fetch = time.time()
            logger.debug("MacroGate regime updated: %s", regime)
        except Exception as exc:
            logger.error("HttpDaemon macro fetch failed: %s", exc)

    @property
    def is_alive(self) -> bool:
        return self._thread.is_alive()
