"""
VetoFilter — Session-aware spread veto.

Uses per-session rolling p80 spread as baseline.
Blocks trading when current spread > 2x p80 (configurable multiplier).
Falls back to hardcoded session thresholds until 50 samples collected.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field

from config import (
    SPREAD_VETO_MULTIPLIER,
    SPREAD_TRACKER_MIN_SAMPLES,
    SPREAD_SESSION_FALLBACKS,
)
from utils import get_session

logger = logging.getLogger(__name__)

_SESSIONS = ("ASIA", "EUROPE", "OVERLAP", "US")


@dataclass
class SpreadTracker:
    """
    Tracks spread per session using a rolling deque (maxlen=500).
    Computes p80 percentile for the active session.
    """
    _session_spreads: dict[str, deque] = field(default_factory=lambda: {
        s: deque(maxlen=500) for s in _SESSIONS
    }, repr=False)

    def record(self, spread_points: float, hour_utc: int) -> None:
        """Add a spread observation to the appropriate session bucket."""
        session = get_session(hour_utc)
        self._session_spreads[session].append(float(spread_points))

    def get_threshold(self, session: str) -> float:
        """
        Return the veto threshold for a session.
        If < MIN_SAMPLES, use session fallback * multiplier.
        Else use p80 * multiplier.
        """
        data = self._session_spreads[session]

        if len(data) < SPREAD_TRACKER_MIN_SAMPLES:
            fallback = SPREAD_SESSION_FALLBACKS.get(session, 35)
            return float(fallback * SPREAD_VETO_MULTIPLIER)

        sorted_data = sorted(data)
        p80_idx = int(len(sorted_data) * 0.8)
        p80 = sorted_data[p80_idx]
        return float(p80 * SPREAD_VETO_MULTIPLIER)

    def sample_count(self, session: str) -> int:
        return len(self._session_spreads[session])


class VetoFilter:
    """
    Gate: blocks trade when spread is abnormally wide.
    Uses SpreadTracker for per-session thresholds.

    Supports two modes:
      - Live mode: pass current tick spread
      - Backtest mode: pass bar spread column (x1.5 adjustment)
    """

    def __init__(self):
        self.tracker = SpreadTracker()

    def record_spread(self, spread_points: float, hour_utc: int) -> None:
        """Call every tick / bar to build spread history."""
        self.tracker.record(spread_points, hour_utc)

    def check(self, spread_points: float, hour_utc: int) -> tuple[bool, str]:
        """
        Returns (can_trade, reason).
        can_trade=True means spread is acceptable.

        Args:
            spread_points: Current spread in broker points
            hour_utc:      Current UTC hour (for session detection)
        """
        session = get_session(hour_utc)
        threshold = self.tracker.get_threshold(session)

        if spread_points > threshold:
            reason = (
                f"Spread veto [{session}]: {spread_points:.1f} pts "
                f"> threshold {threshold:.1f} pts "
                f"(samples={self.tracker.sample_count(session)})"
            )
            logger.debug(reason)
            return False, reason

        return True, ""

    def check_bar(self, bar_spread_points: float, hour_utc: int) -> tuple[bool, str]:
        """
        Backtest mode: bar spread = minimum observed. Apply x1.5 correction.
        (Bar spread is the minimum spread during the bar, not average.)
        """
        adjusted = bar_spread_points * 1.5
        return self.check(adjusted, hour_utc)
