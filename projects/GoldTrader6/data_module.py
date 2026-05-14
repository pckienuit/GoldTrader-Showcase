"""
Data loading for GoldTrader6.

Supports CSV backtests and live/paper data from MetaTrader5. MT5 credentials
are read from config.py, which loads .env placeholders from the project root.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from config import (
    MT5_LOGIN,
    MT5_PASSWORD,
    MT5_SERVER,
    MT5_TERMINAL_PATH,
)


REQUIRED_COLUMNS = {"open", "high", "low", "close"}
OPTIONAL_COLUMNS = {"tick_volume", "spread", "real_volume"}


def load_csv(path: str) -> pd.DataFrame:
    """Load MT5-exported M5 OHLCV CSV data."""
    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    df = pd.read_csv(csv_path, parse_dates=["time"], index_col="time")
    df.columns = [column.strip().lower() for column in df.columns]

    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    before = len(df)
    df.dropna(subset=list(REQUIRED_COLUMNS), inplace=True)
    dropped = before - len(df)
    if dropped:
        print(f"[data] Dropped {dropped} rows with missing OHLC values.")

    df.sort_index(inplace=True)
    invalid = (df["high"] < df["low"]).sum()
    if invalid:
        raise ValueError(f"Invalid OHLC data: {invalid} rows have high < low")

    print(f"[data] Loaded {len(df):,} bars from {csv_path.name}")
    print(f"[data] Date range: {df.index[0]} -> {df.index[-1]}")
    return df


def initialize_mt5():
    """
    Initialize MetaTrader5 using .env/config credentials.

    Retries up to 3 times with exponential backoff to handle IPC timeout
    when the MT5 terminal is slow to start.
    """
    import time

    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise RuntimeError(
            "MetaTrader5 package is not installed. "
            "Install it with: pip install MetaTrader5"
        ) from exc

    init_kwargs = {}
    if MT5_TERMINAL_PATH:
        init_kwargs["path"] = MT5_TERMINAL_PATH
    if MT5_LOGIN is not None:
        init_kwargs["login"] = MT5_LOGIN
    if MT5_PASSWORD:
        init_kwargs["password"] = MT5_PASSWORD
    if MT5_SERVER:
        init_kwargs["server"] = MT5_SERVER

    MAX_RETRIES = 3
    RETRY_DELAY = 2  # seconds, doubles each attempt

    for attempt in range(1, MAX_RETRIES + 1):
        if mt5.initialize(**init_kwargs):
            return mt5

        err = mt5.last_error()
        err_code = err[0] if isinstance(err, tuple) else err

        # -10005 = IPC timeout: terminal not open or still starting up
        if err_code == -10005 and attempt < MAX_RETRIES:
            wait = RETRY_DELAY * attempt
            print(
                f"[MT5] IPC timeout (attempt {attempt}/{MAX_RETRIES}). "
                f"Retrying in {wait}s — make sure MT5 terminal is open and logged in..."
            )
            time.sleep(wait)
            mt5.shutdown()  # reset before next attempt
        else:
            mt5.shutdown()
            raise RuntimeError(
                f"MT5 initialize failed after {attempt} attempt(s): {err}\n"
                "  → Ensure MetaTrader5 terminal is running and you are logged in.\n"
                "  → Check MT5_TERMINAL_PATH, MT5_LOGIN, MT5_SERVER in your .env file."
            )

    # Should never reach here
    raise RuntimeError("MT5 initialize failed: max retries exceeded.")


def _timeframe_value(mt5, timeframe: str):
    tf_map = {
        "M1": mt5.TIMEFRAME_M1,
        "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1,
        "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1,
    }
    key = timeframe.upper()
    if key not in tf_map:
        raise ValueError(f"Unsupported timeframe '{timeframe}'. Choose from {sorted(tf_map)}")
    return tf_map[key]


def load_mt5_live(symbol: str, timeframe: str = "M5", bars: int = 500) -> pd.DataFrame:
    """Fetch recent OHLCV bars from MetaTrader5."""
    mt5 = initialize_mt5()
    try:
        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"MT5 symbol_select failed for {symbol}: {mt5.last_error()}")

        rates = mt5.copy_rates_from_pos(symbol, _timeframe_value(mt5, timeframe), 0, bars)
        if rates is None or len(rates) == 0:
            raise RuntimeError(f"No MT5 data returned for {symbol} {timeframe}: {mt5.last_error()}")

        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.set_index("time", inplace=True)
        df.sort_index(inplace=True)

        print(f"[data] Fetched {len(df):,} bars from MT5 ({symbol} {timeframe})")
        return df
    finally:
        mt5.shutdown()


def preprocess(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure numeric OHLC values and add log returns for volatility models."""
    result = df.copy()
    for col in REQUIRED_COLUMNS:
        result[col] = result[col].astype(float)

    result["returns"] = np.log(result["close"] / result["close"].shift(1))
    result["returns"] = result["returns"].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return result


def get_data(
    path: Optional[str] = None,
    symbol: str = "XAUUSDm",
    timeframe: str = "M5",
    bars: int = 500,
    mode: str = "csv",
) -> pd.DataFrame:
    """Unified CSV/live data entry point."""
    selected_mode = mode.lower()
    if selected_mode == "csv":
        if path is None:
            raise ValueError("path must be provided when mode='csv'")
        df = load_csv(path)
    elif selected_mode == "live":
        df = load_mt5_live(symbol, timeframe, bars)
    else:
        raise ValueError(f"Unknown mode '{mode}'. Use 'csv' or 'live'.")

    return preprocess(df)


if __name__ == "__main__":
    print("=" * 55)
    print("  data_module.py -- Self Test")
    print("=" * 55)

    data = get_data(path="xauusd_m5.csv", mode="csv")
    print(f"\nShape      : {data.shape}")
    print(f"Columns    : {list(data.columns)}")
    print(f"Index type : {type(data.index)}")
    print(f"\nFirst 3 rows:\n{data.head(3)}")
    print(f"\nLast 3 rows:\n{data.tail(3)}")
    print(f"\nNaN count:\n{data.isnull().sum()}")
    print("\n[PASS] data_module OK.")
