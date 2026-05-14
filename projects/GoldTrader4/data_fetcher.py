"""
MS-FQTS Data Fetcher
Handles MT5 market data, FRED macro data, and term structure.
"""
import logging
from datetime import datetime, timedelta

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

import config

logger = logging.getLogger(__name__)


class DataFetcher:
    """Fetches OHLCV from MT5, macro data from FRED, and term structure."""

    def __init__(self, symbol: str = None):
        self.symbol = symbol or config.SYMBOL
        self._fred_client = None
        self._rates_cache = {"value": None, "timestamp": None}
        self._cache_ttl = timedelta(hours=4)

    # ─── MT5 Connection ──────────────────────────────────────────────

    def connect_mt5(self) -> bool:
        """Initialize MT5 terminal and login."""
        kwargs = {
            "login": config.MT5_LOGIN,
            "password": config.MT5_PASSWORD,
            "server": config.MT5_SERVER,
        }
        if config.MT5_PATH:
            kwargs["path"] = config.MT5_PATH

        if not mt5.initialize(**kwargs):
            logger.error("MT5 initialize failed: %s", mt5.last_error())
            return False

        info = mt5.account_info()
        if info is None:
            logger.error("MT5 login failed: %s", mt5.last_error())
            mt5.shutdown()
            return False

        logger.info(
            "MT5 connected | Account: %d | Balance: %.2f %s | Server: %s",
            info.login, info.balance, info.currency, info.server,
        )

        if not mt5.symbol_select(self.symbol, True):
            logger.error("Symbol %s not found or cannot be selected", self.symbol)
            mt5.shutdown()
            return False

        return True

    # ─── OHLCV ───────────────────────────────────────────────────────

    def fetch_ohlcv(self, timeframe=mt5.TIMEFRAME_H1, bars: int = 200) -> pd.DataFrame:
        """Fetch OHLCV + tick_volume from MT5."""
        rates = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, bars)
        if rates is None or len(rates) == 0:
            logger.error("Failed to fetch OHLCV for %s: %s", self.symbol, mt5.last_error())
            return pd.DataFrame()

        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.set_index("time", inplace=True)
        df.rename(columns={"tick_volume": "volume"}, inplace=True)
        logger.info("Fetched %d H1 bars for %s (latest: %s)", len(df), self.symbol, df.index[-1])
        return df

    # ─── Open Interest ───────────────────────────────────────────────

    def fetch_open_interest(self) -> float:
        """
        Fetch Open Interest from symbol_info.
        For Forex/CFD symbols like XAUUSDm, OI isn't available natively.
        Falls back to session_interest as proxy, or returns 0.
        """
        info = mt5.symbol_info(self.symbol)
        if info is None:
            logger.warning("Cannot fetch symbol info for OI")
            return 0.0

        oi = getattr(info, "session_interest", 0.0)
        if oi == 0.0:
            logger.debug("OI not available for %s, using volume proxy", self.symbol)
        return float(oi)

    # ─── FRED Macro Data ─────────────────────────────────────────────

    def _get_fred_client(self):
        """Lazily initialize FRED client."""
        if self._fred_client is None:
            if not config.FRED_API_KEY:
                logger.warning("FRED_API_KEY not set, macro data will use fallback")
                return None
            try:
                from fredapi import Fred
                self._fred_client = Fred(api_key=config.FRED_API_KEY)
            except Exception as e:
                logger.error("Failed to init FRED client: %s", e)
                return None
        return self._fred_client

    def fetch_real_rates(self) -> float:
        """
        Fetch US 10Y TIPS yield (DFII10) from FRED.
        Returns latest value with 4-hour caching.
        Falls back to yfinance TIP ETF yield spread if FRED unavailable.
        """
        now = datetime.utcnow()
        if (
            self._rates_cache["value"] is not None
            and self._rates_cache["timestamp"]
            and (now - self._rates_cache["timestamp"]) < self._cache_ttl
        ):
            return self._rates_cache["value"]

        fred = self._get_fred_client()
        if fred:
            try:
                series = fred.get_series("DFII10", observation_start=now - timedelta(days=30))
                if series is not None and len(series) > 0:
                    val = float(series.dropna().iloc[-1])
                    self._rates_cache = {"value": val, "timestamp": now}
                    logger.info("FRED DFII10 (US 10Y Real Rate): %.3f%%", val)
                    return val
            except Exception as e:
                logger.warning("FRED fetch failed: %s, trying yfinance fallback", e)

        val = self._fetch_real_rates_yfinance()
        self._rates_cache = {"value": val, "timestamp": now}
        return val

    def _fetch_real_rates_yfinance(self) -> float:
        """Fallback: estimate real rates when FRED is unavailable.
        
        NOTE: TIP ETF price pct_change is NOT a real rate proxy.
        Instead, use the last known FRED value if available,
        or a conservative default of 1.5% (typical 10Y TIPS yield).
        """
        # First, try to return last known good FRED value
        if self._rates_cache["value"] is not None:
            logger.warning(
                "FRED unavailable, reusing last cached real rate: %.3f%%",
                self._rates_cache["value"],
            )
            return self._rates_cache["value"]

        try:
            import yfinance as yf
            # Use ^TNX (10Y Treasury) - ^FVX (5Y Treasury) as rough real rate proxy
            tnx = yf.Ticker("^TNX")
            hist = tnx.history(period="5d")
            if not hist.empty:
                nominal_yield = hist["Close"].iloc[-1]
                # Rough real rate ≈ nominal - 2.3% (avg breakeven inflation)
                real_rate_est = nominal_yield - 2.3
                real_rate_est = float(np.clip(real_rate_est, -3.0, 3.0))
                logger.info("yfinance TNX-derived real rate estimate: %.3f%%", real_rate_est)
                return real_rate_est
        except Exception as e:
            logger.warning("yfinance fallback failed: %s", e)

        # Conservative default: typical real rate environment
        logger.warning("All real rate sources failed, using default 1.5%%")
        return 1.5

    # ─── Term Structure ──────────────────────────────────────────────

    def get_term_structure(self) -> float:
        """
        Calculate term structure spread (front - next month).
        For XAUUSDm (CFD), no actual futures expiries exist.
        Uses a robust synthetic proxy based on short-term vs medium-term
        price momentum as a contango/backwardation indicator.

        Returns:
            float: Negative = backwardation-like, Positive = contango-like.
                   Range roughly [-2, 2].
        """
        try:
            short_rates = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_H1, 0, 24)
            long_rates = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_D1, 0, 30)

            if short_rates is None or long_rates is None:
                logger.warning("Term structure data unavailable, returning 0")
                return 0.0

            short_df = pd.DataFrame(short_rates)
            long_df = pd.DataFrame(long_rates)

            short_avg = short_df["close"].mean()
            long_avg = long_df["close"].mean()

            if long_avg == 0:
                return 0.0

            spread = ((short_avg - long_avg) / long_avg) * 100

            spread_clamped = np.clip(spread, -2.0, 2.0)

            logger.info(
                "Term Structure proxy: short_avg=%.2f, long_avg=%.2f, spread=%.4f",
                short_avg, long_avg, spread_clamped,
            )
            return float(spread_clamped)

        except Exception as e:
            logger.error("Term structure calculation failed: %s", e)
            return 0.0
