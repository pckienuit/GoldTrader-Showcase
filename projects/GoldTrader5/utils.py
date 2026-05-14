"""
MT5 call wrapper with timeout.
All MT5 calls in main thread go through mt5_call_with_timeout().
"""

import concurrent.futures
import logging
import time
import threading

logger = logging.getLogger(__name__)

# Single-worker executor — enforces single-thread MT5 semantics
_mt5_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

# Rate limiter state
_last_mt5_call_time: float = 0.0
_rate_lock = threading.Lock()


def mt5_call_with_timeout(fn, *args, timeout: float = 5.0, default=None):
    """
    Submit an MT5 function call to the single-worker executor.
    Returns default if the call times out or raises an exception.
    """
    future = _mt5_executor.submit(fn, *args)
    try:
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        logger.error("MT5 %s timeout after %.1fs", fn.__name__, timeout)
        return default
    except Exception as exc:
        logger.error("MT5 %s error: %s", fn.__name__, exc)
        return default


def rate_limited_mt5_call(fn, *args, min_interval_ms: float = 100,
                           timeout: float = 5.0, default=None):
    """
    Rate-limited MT5 call. Enforces min_interval_ms between calls.
    Guards against Exness anti-abuse detection.
    """
    global _last_mt5_call_time
    with _rate_lock:
        now = time.monotonic()
        elapsed_ms = (now - _last_mt5_call_time) * 1000
        if elapsed_ms < min_interval_ms:
            time.sleep((min_interval_ms - elapsed_ms) / 1000)
        _last_mt5_call_time = time.monotonic()

    return mt5_call_with_timeout(fn, *args, timeout=timeout, default=default)


def get_session(hour_utc: int) -> str:
    """Map UTC hour to trading session name."""
    if 0 <= hour_utc < 7:
        return "ASIA"
    if 7 <= hour_utc < 12:
        return "EUROPE"
    if 12 <= hour_utc < 17:
        return "OVERLAP"
    return "US"
