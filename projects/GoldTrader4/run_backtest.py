"""
MS-FQTS Backtest Runner
Usage:
    python run_backtest.py
    python run_backtest.py --start 2026-01-01 --end 2026-03-26 --balance 2000
    python run_backtest.py --csv-h1 data/h1.csv --csv-m5 data/m5.csv
"""
import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)-8s | %(name)-20s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("backtest.log", encoding="utf-8"),
    ],
)

from backtest import BacktestConfig, BacktestEngine, generate_report


def parse_args():
    p = argparse.ArgumentParser(description="MS-FQTS Backtester")
    p.add_argument("--start",   default="2026-01-01", help="Start date YYYY-MM-DD")
    p.add_argument("--end",     default="2026-03-26", help="End date   YYYY-MM-DD")
    p.add_argument("--balance", type=float, default=2_000.0, help="Initial balance")
    p.add_argument("--csv-h1",  type=Path, default=None, help="Path to H1 OHLCV CSV")
    p.add_argument("--csv-m5",  type=Path, default=None, help="Path to M5 OHLCV CSV")
    p.add_argument("--csv-d1",  type=Path, default=None, help="Path to D1 OHLCV CSV")
    p.add_argument("--csv-rates", type=Path, default=None, help="Path to real_rates CSV")
    p.add_argument("--output",  type=Path, default=Path("."), help="Output directory for CSVs")
    return p.parse_args()


def main():
    args = parse_args()

    cfg = BacktestConfig(
        start=datetime.strptime(args.start, "%Y-%m-%d"),
        end=datetime.strptime(args.end, "%Y-%m-%d"),
        initial_balance=args.balance,
        ohlcv_csv_h1=args.csv_h1,
        ohlcv_csv_m5=args.csv_m5,
        ohlcv_csv_d1=args.csv_d1,
        real_rates_csv=args.csv_rates,
    )

    engine = BacktestEngine(cfg)
    trades = engine.run()
    equity = engine.get_equity_curve()

    args.output.mkdir(parents=True, exist_ok=True)
    generate_report(trades, cfg.initial_balance, equity, output_dir=args.output)


if __name__ == "__main__":
    main()
