"""
DataFetcher — Multi-timeframe OHLCV data from MT5.
All MT5 calls go through rate_limited_mt5_call().
Returns pandas DataFrames with UTC-aware timestamps.
"""

import logging
import time
from typing import Optional

import pandas as pd

from config import (
    SYMBOL, BARS_M30, BARS_M5, BARS_H1,
    MT5_MIN_REQUEST_INTERVAL_MS, MT5_CALL_TIMEOUT_S,
)
from utils import rate_limited_mt5_call

logger = logging.getLogger(__name__)


def _tf_to_mt5(tf_str: str):
    """Convert string timeframe to MT5 constant (lazy import to allow testing without MT5)."""
    import MetaTrader5 as mt5
    mapping = {
        "M1": mt5.TIMEFRAME_M1,
        "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1,
        "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1,
    }
    if tf_str not in mapping:
        raise ValueError(f"Unknown timeframe: {tf_str}")
    return mapping[tf_str]


def _fetch_ohlcv(symbol: str, tf_str: str, n_bars: int) -> Optional[pd.DataFrame]:
    """
    Fetch n_bars of OHLCV for symbol/timeframe.
    Returns DataFrame or None on failure.
    Columns: time, open, high, low, close, tick_volume, spread, real_volume
    """
    import MetaTrader5 as mt5

    tf = _tf_to_mt5(tf_str)

    rates = rate_limited_mt5_call(
        mt5.copy_rates_from_pos,
        symbol, tf, 0, n_bars,
        min_interval_ms=MT5_MIN_REQUEST_INTERVAL_MS,
        timeout=MT5_CALL_TIMEOUT_S,
        default=None,
    )

    if rates is None or len(rates) == 0:
        logger.warning("DataFetcher: no data for %s %s", symbol, tf_str)
        return None

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df.set_index("time", inplace=True, drop=False)  # Keep 'time' column for candle dedup

    if len(df) < 50:
        logger.warning("DataFetcher: insufficient bars %d for %s %s", len(df), symbol, tf_str)
        return None

    return df


class DataFetcher:
    """
    Multi-timeframe data fetcher for main signal cycle.
    Caches last successful data per TF to avoid complete failure on transient errors.
    """

    def __init__(self, symbol: str = SYMBOL):
        self.symbol = symbol
        self._cache: dict[str, pd.DataFrame] = {}

    def fetch_multi_tf(self) -> Optional[dict[str, pd.DataFrame]]:
        """
        Fetch M30, M5, H1 in sequence (single-thread MT5 rule).
        Returns dict {"M30": df, "M5": df, "H1": df} or None if any required TF fails.

        H1 failure is tolerated (returns cached). M30 and M5 failures → return None.
        """
        requests = [
            ("M30", BARS_M30),
            ("M5",  BARS_M5),
            ("H1",  BARS_H1),
        ]

        result: dict[str, pd.DataFrame] = {}

        for tf_str, n_bars in requests:
            df = _fetch_ohlcv(self.symbol, tf_str, n_bars)

            if df is not None:
                self._cache[tf_str] = df
                result[tf_str] = df
            elif tf_str in self._cache:
                logger.warning("DataFetcher: using cached data for %s", tf_str)
                result[tf_str] = self._cache[tf_str]
            elif tf_str in ("M30", "M5"):
                # Required timeframes — fail signal cycle
                logger.error("DataFetcher: required TF %s unavailable, skipping cycle", tf_str)
                return None
            else:
                # Optional context TF — skip gracefully
                logger.warning("DataFetcher: optional TF %s unavailable and no cache", tf_str)

        return result if "M30" in result and "M5" in result else None

    def fetch_single(self, tf_str: str, n_bars: int) -> Optional[pd.DataFrame]:
        """Fetch a single timeframe. Useful for backtest and ad-hoc calls."""
        return _fetch_ohlcv(self.symbol, tf_str, n_bars)

    def is_data_fresh(self, data: dict[str, pd.DataFrame], max_age_candles: int = 2) -> bool:
        """
        Check whether M30 data is recent.
        Returns False if the last candle is more than max_age_candles * 30 min old.
        """
        df = data.get("M30")
        if df is None or df.empty:
            return False

        last_time = df["time"].iloc[-1]
        now_utc = pd.Timestamp.utcnow()
        age_minutes = (now_utc - last_time).total_seconds() / 60

        if age_minutes > max_age_candles * 30:
            logger.warning("DataFetcher: M30 data stale (%.0f min old)", age_minutes)
            return False

        return True
