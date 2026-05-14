"""
scripts/fetch_history.py — Download historical OHLCV data from MT5.

Downloads M30 and H1 OHLCV bars for backtesting.
Requires MT5 terminal to be open and logged in.

Usage:
  python scripts/fetch_history.py --months 12 --out data/
  python scripts/fetch_history.py --months 6 --symbol XAUUSDm --out data/
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

# ── Try importing MT5 ─────────────────────────────────────────────────────────
try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False

# ── Setup ─────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("fetch_history")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Download OHLCV history from MT5")
    p.add_argument("--months",  type=int,   default=12,        help="Months of history to download (default: 12)")
    p.add_argument("--symbol",  type=str,   default="XAUUSDm", help="Symbol (default: XAUUSDm)")
    p.add_argument("--out",     type=str,   default="data",    help="Output directory (default: data/)")
    p.add_argument("--login",   type=int,   default=None,      help="MT5 login (or use .env MT5_LOGIN)")
    p.add_argument("--password", type=str,  default=None,      help="MT5 password (or use .env MT5_PASSWORD)")
    p.add_argument("--server",  type=str,   default=None,      help="MT5 server (or use .env MT5_SERVER)")
    return p.parse_args()


def connect(args) -> bool:
    """Initialize MT5 connection."""
    login    = args.login    or int(os.getenv("MT5_LOGIN",    "0"))
    password = args.password or os.getenv("MT5_PASSWORD", "")
    server   = args.server   or os.getenv("MT5_SERVER",   "")

    if not mt5.initialize(login=login, password=password, server=server):
        logger.error("MT5 initialize failed: %s", mt5.last_error())
        return False
    logger.info("Connected to %s", mt5.terminal_info().company)
    return True


def fetch_bars(symbol: str, timeframe: int, n_bars: int, tf_label: str) -> pd.DataFrame:
    """Download bars and return as DataFrame."""
    logger.info("Fetching %s %s (%d bars)...", symbol, tf_label, n_bars)
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, n_bars)
    if rates is None or len(rates) == 0:
        logger.error("No data returned for %s %s (error: %s)", symbol, tf_label, mt5.last_error())
        sys.exit(1)

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    # Rename tick_volume for clarity
    df = df.rename(columns={"tick_volume": "tick_volume"})

    # Keep only standard columns
    cols = ["time", "open", "high", "low", "close", "tick_volume", "spread"]
    df = df[[c for c in cols if c in df.columns]]

    logger.info("%s %s: %d bars from %s to %s",
                symbol, tf_label, len(df),
                df["time"].iloc[0].date(), df["time"].iloc[-1].date())
    return df


def main() -> None:
    args = parse_args()

    if not MT5_AVAILABLE:
        logger.error("MetaTrader5 not installed. Run: pip install MetaTrader5")
        sys.exit(1)

    if not connect(args):
        sys.exit(1)

    # Compute bar counts (approximate)
    m30_per_day = 48       # 30-min bars per trading day
    h1_per_day  = 24

    # Account for weekends (5 trading days / 7)
    trading_day_ratio = 5 / 7
    days = args.months * 30
    bars_m30 = int(days * trading_day_ratio * m30_per_day) + 500   # +500 buffer
    bars_h1  = int(days * trading_day_ratio * h1_per_day)  + 200

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # Download M30
    df_m30 = fetch_bars(args.symbol, mt5.TIMEFRAME_M30, bars_m30, "M30")
    m30_path = out / f"{args.symbol}_M30.csv"
    df_m30.to_csv(m30_path, index=False)
    logger.info("Saved M30 → %s", m30_path)

    # Download H1
    df_h1 = fetch_bars(args.symbol, mt5.TIMEFRAME_H1, bars_h1, "H1")
    h1_path = out / f"{args.symbol}_H1.csv"
    df_h1.to_csv(h1_path, index=False)
    logger.info("Saved H1  → %s", h1_path)

    mt5.shutdown()
    logger.info("Done. Run backtest with:")
    logger.info("  python run_backtest.py --m30 %s --h1 %s --walk-forward", m30_path, h1_path)


if __name__ == "__main__":
    main()
