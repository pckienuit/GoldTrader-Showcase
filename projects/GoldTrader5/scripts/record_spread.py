"""
scripts/record_spread.py — Record live spread data from MT5 by session.

Runs for DURATION_HOURS and records the bid-ask spread every POLL_INTERVAL_S.
Outputs a CSV with per-session p50/p80 spread statistics used as SpreadModel P1 input.

Usage:
  python scripts/record_spread.py --hours 336   # 2 weeks
  python scripts/record_spread.py --hours 48 --symbol XAUUSDm --out data/spread_profile.csv

Output CSV format:
  session,p50,p80,mean,count
  ASIA,18.5,25.0,19.1,2847
  EUROPE,22.0,32.0,23.5,4102
  OVERLAP,35.0,55.0,38.2,1984
  NY,28.0,42.0,30.1,3201
  OFF,12.0,18.0,13.5,892
"""

from __future__ import annotations

import argparse
import csv
import logging
import os
import signal
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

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
logger = logging.getLogger("record_spread")


# Sessions (UTC hours)
SESSION_MAP = {
    "ASIA":    range(0, 8),
    "EUROPE":  range(7, 13),
    "OVERLAP": range(13, 17),
    "NY":      range(17, 22),
    "OFF":     range(22, 24),
}


def get_session(hour: int) -> str:
    for name, hours in SESSION_MAP.items():
        if hour in hours:
            return name
    return "OFF"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Record live spread profile from MT5")
    p.add_argument("--hours",   type=float, default=336.0,
                   help="Duration to record in hours (default: 336 = 2 weeks)")
    p.add_argument("--symbol",  type=str,   default="XAUUSDm")
    p.add_argument("--out",     type=str,   default="data/spread_profile.csv")
    p.add_argument("--poll",    type=float, default=5.0,
                   help="Poll interval in seconds (default: 5)")
    p.add_argument("--login",   type=int,   default=None)
    p.add_argument("--password", type=str,  default=None)
    p.add_argument("--server",  type=str,   default=None)
    return p.parse_args()


def connect(args) -> bool:
    login    = args.login    or int(os.getenv("MT5_LOGIN",    "0"))
    password = args.password or os.getenv("MT5_PASSWORD", "")
    server   = args.server   or os.getenv("MT5_SERVER",   "")
    if not mt5.initialize(login=login, password=password, server=server):
        logger.error("MT5 initialize failed: %s", mt5.last_error())
        return False
    logger.info("Connected: %s", mt5.terminal_info().company)
    return True


def save_profile(session_data: dict[str, list[float]], out_path: str) -> None:
    """Compute and save p50/p80 statistics per session."""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    for session in ["ASIA", "EUROPE", "OVERLAP", "NY", "OFF"]:
        spreads = session_data.get(session, [])
        if not spreads:
            continue
        arr = np.array(spreads)
        rows.append({
            "session": session,
            "p50":     round(float(np.percentile(arr, 50)), 2),
            "p80":     round(float(np.percentile(arr, 80)), 2),
            "mean":    round(float(arr.mean()), 2),
            "count":   len(spreads),
        })

    with open(p, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["session", "p50", "p80", "mean", "count"])
        writer.writeheader()
        writer.writerows(rows)

    logger.info("Spread profile saved to %s (%d sessions)", out_path, len(rows))
    for row in rows:
        logger.info("  %-8s p50=%-6.1f p80=%-6.1f n=%d", row["session"], row["p50"], row["p80"], row["count"])


def main() -> None:
    args = parse_args()

    if not MT5_AVAILABLE:
        logger.error("MetaTrader5 not installed. Run: pip install MetaTrader5")
        sys.exit(1)

    if not connect(args):
        sys.exit(1)

    symbol_info = mt5.symbol_info(args.symbol)
    if symbol_info is None:
        logger.error("Symbol %s not found", args.symbol)
        mt5.shutdown()
        sys.exit(1)

    point = symbol_info.point
    end_time = time.time() + args.hours * 3600
    session_data: dict[str, list[float]] = defaultdict(list)
    recorded = 0
    _stop = False

    def handle_signal(signum, frame):
        nonlocal _stop
        logger.info("Stop signal received — saving profile...")
        _stop = True

    signal.signal(signal.SIGINT,  handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info("Recording spread for %s for %.1f hours (poll every %.0fs). Ctrl+C to stop early.",
                args.symbol, args.hours, args.poll)

    while time.time() < end_time and not _stop:
        tick = mt5.symbol_info_tick(args.symbol)
        if tick is not None:
            spread_pts = round((tick.ask - tick.bid) / point, 1)
            hour       = datetime.fromtimestamp(tick.time, tz=timezone.utc).hour
            session    = get_session(hour)
            session_data[session].append(spread_pts)
            recorded += 1

            if recorded % 100 == 0:
                elapsed_h = (args.hours * 3600 - (end_time - time.time())) / 3600
                logger.info("Recorded %d samples (%.1fh elapsed). Current spread: %.1f pts [%s]",
                            recorded, elapsed_h, spread_pts, session)

        time.sleep(args.poll)

    mt5.shutdown()

    if recorded == 0:
        logger.error("No spread data recorded!")
        sys.exit(1)

    save_profile(dict(session_data), args.out)
    logger.info("Recording complete. %d total samples.", recorded)


if __name__ == "__main__":
    main()
