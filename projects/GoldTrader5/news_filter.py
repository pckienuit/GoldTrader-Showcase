"""
NewsFilter — High-impact news calendar with fail-safe.

CRITICAL: If calendar unavailable → block ALL trades (no trade blind).
Runs HTTP fetch in daemon thread. Main thread reads immutable _calendar tuple.

Supported: ForexFactory JSON feed (public, no API key needed).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

import requests

from config import (
    NEWS_BLOCK_MINUTES,
    NEWS_SYMBOLS,
    NEWS_CALENDAR_URL,
    HTTP_TIMEOUT_S,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NewsEvent:
    title: str
    currency: str
    impact: str       # "High" | "Medium" | "Low"
    event_time: datetime  # UTC aware


class NewsFilter:
    """
    Calendar cache. Updated by HttpDaemon thread.
    Main thread calls is_blocked() — reads _calendar atomically (GIL).
    """

    def __init__(self):
        self._calendar: tuple[NewsEvent, ...] = ()   # immutable snapshot
        self._last_fetch_time: float = 0.0
        self._fetch_interval_s: float = 3600.0       # refresh every hour
        self._available: bool = False                # True once first fetch succeeds

    # ── Daemon-side ───────────────────────────────────────────────────────────

    def needs_refresh(self) -> bool:
        return time.time() - self._last_fetch_time >= self._fetch_interval_s

    def fetch_and_update(self, timeout: float = HTTP_TIMEOUT_S) -> None:
        """
        Fetch calendar and update _calendar (immutable tuple atomic write).
        Called by HttpDaemon. Raises on failure — daemon catches and logs.
        """
        events = self._fetch_raw(timeout=timeout)
        self._calendar = tuple(events)
        self._last_fetch_time = time.time()
        self._available = True
        logger.info("NewsFilter: loaded %d events", len(self._calendar))

    def _fetch_raw(self, timeout: float = HTTP_TIMEOUT_S) -> list[NewsEvent]:
        """Download and parse the forex factory calendar JSON."""
        resp = requests.get(NEWS_CALENDAR_URL, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()

        events = []
        for item in data:
            currency = item.get("country", "").upper()
            impact   = item.get("impact", "").capitalize()
            title    = item.get("title", "")
            date_str = item.get("date", "")
            time_str = item.get("time", "")

            if impact not in ("High",):
                continue

            if not any(sym in currency for sym in NEWS_SYMBOLS):
                continue

            try:
                event_time = _parse_ff_datetime(date_str, time_str)
            except Exception:
                continue

            events.append(NewsEvent(
                title=title,
                currency=currency,
                impact=impact,
                event_time=event_time,
            ))

        return events

    # ── Main-thread side ──────────────────────────────────────────────────────

    def is_blocked(self, now_utc: Optional[datetime] = None) -> tuple[bool, str]:
        """
        Returns (blocked, reason).

        FAIL-SAFE: If _available is False (calendar never loaded), block all trades.
        """
        if not self._available:
            return True, "NewsFilter: calendar not yet loaded — blocking trade (fail-safe)"

        now = now_utc or datetime.now(timezone.utc)
        window = timedelta(minutes=NEWS_BLOCK_MINUTES)

        for event in self._calendar:
            delta = abs(event.event_time - now)
            if delta <= window:
                return True, (
                    f"News blocked: '{event.title}' ({event.currency}) "
                    f"in {delta.seconds // 60} min"
                )

        return False, ""

    @property
    def event_count(self) -> int:
        return len(self._calendar)

    @property
    def is_calendar_available(self) -> bool:
        return self._available

    def inject_events(self, events: list[NewsEvent]) -> None:
        """Test helper: manually set calendar without HTTP."""
        self._calendar = tuple(events)
        self._available = True
        self._last_fetch_time = time.time()


def _parse_ff_datetime(date_str: str, time_str: str) -> datetime:
    """
    Parse ForexFactory date + time strings into UTC-aware datetime.
    FF uses format: date='01-07-2025', time='8:30am'
    """
    from datetime import datetime as dt
    import re

    # Combine and try common formats
    combined = f"{date_str} {time_str}".strip()

    # ForexFactory: "01-07-2025 8:30am"
    for fmt in ["%m-%d-%Y %I:%M%p", "%m-%d-%Y %I%p", "%Y-%m-%dT%H:%M:%S"]:
        try:
            parsed = dt.strptime(combined, fmt)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            continue

    # ISO fallback
    try:
        return dt.fromisoformat(date_str).replace(tzinfo=timezone.utc)
    except Exception:
        raise ValueError(f"Cannot parse news datetime: '{date_str}' '{time_str}'")
