import argparse
from pathlib import Path
from typing import List

import pandas as pd

from backtesting.framework import BacktestEngine
from strategies.base_strategy import BaseStrategy
from strategies.dual_momentum import DualMomentum
from strategies.grid_trading import GridTrading
from strategies.hf_scalping import HFScalping
from strategies.range_fade import RangeFade


def _build_strategy_registry() -> dict[str, type[BaseStrategy]]:
    return {
        "dual_momentum": DualMomentum,
        "hf_scalping": HFScalping,
        "range_fade": RangeFade,
        "grid_trading": GridTrading,
    }


def load_candles_from_csv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df.columns = [str(col).strip().lower() for col in df.columns]

    required_price = {"open", "high", "low", "close"}
    missing_price = required_price.difference(df.columns)
    if missing_price:
        raise ValueError(f"CSV missing price columns: {sorted(missing_price)}")

    if "time" not in df.columns:
        raise ValueError("CSV must include 'time' column")

    if "volume" not in df.columns:
        if "tick_volume" in df.columns:
            df["volume"] = df["tick_volume"]
        else:
            df["volume"] = 1

    df["time"] = pd.to_datetime(df["time"], errors="coerce")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["time", "open", "high", "low", "close", "volume"]).reset_index(drop=True)
    if df.empty:
        raise ValueError("CSV has no valid rows after cleaning")

    return df


def build_strategies(strategy_keys: List[str], include_disabled: bool = False) -> List[BaseStrategy]:
    registry = _build_strategy_registry()
    if not strategy_keys:
        chosen_keys = list(registry.keys())
    else:
        chosen_keys = strategy_keys

    strategies: List[BaseStrategy] = []
    for key in chosen_keys:
        if key not in registry:
            valid = ", ".join(sorted(registry.keys()))
            raise ValueError(f"Unknown strategy '{key}'. Available: {valid}")
        instance = registry[key]()
        if include_disabled or instance.is_enabled:
            strategies.append(instance)

    if not strategies:
        raise ValueError("No strategies selected. Enable in config or use --include-disabled")
    return strategies


def print_report_table(reports: dict):
    header = f"{'Strategy':<18} {'Trades':>6} {'WinRate%':>10} {'NetPts':>12} {'MaxDD':>12}"
    print(header)
    print("-" * len(header))

    for name, report in reports.items():
        print(
            f"{name:<18} {report.total_trades:>6} {report.win_rate:>10.2f} "
            f"{report.net_points:>12.5f} {report.max_drawdown_points:>12.5f}"
        )


def export_trades(reports: dict, output_path: Path):
    rows = []
    for _, report in reports.items():
        for trade in report.trades:
            rows.append(
                {
                    "strategy_name": trade.strategy_name,
                    "action": trade.action,
                    "entry_time": trade.entry_time,
                    "exit_time": trade.exit_time,
                    "entry_price": trade.entry_price,
                    "exit_price": trade.exit_price,
                    "sl_price": trade.sl_price,
                    "tp_price": trade.tp_price,
                    "pnl_points": trade.pnl_points,
                    "result": trade.result,
                }
            )

    pd.DataFrame(rows).to_csv(output_path, index=False)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run strategy backtests from historical CSV data")
    parser.add_argument("--csv", required=True, help="Path to historical candles CSV")
    parser.add_argument(
        "--strategies",
        default="",
        help="Comma-separated strategy keys: dual_momentum,hf_scalping,range_fade,grid_trading",
    )
    parser.add_argument("--warmup", type=int, default=60, help="Warmup bars before evaluating signals")
    parser.add_argument("--include-disabled", action="store_true", help="Include strategies disabled in config")
    parser.add_argument("--trades-out", default="", help="Optional output CSV path for trade-by-trade log")
    return parser.parse_args()


def main():
    args = parse_args()
    csv_path = Path(args.csv)

    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    strategy_keys = [item.strip() for item in args.strategies.split(",") if item.strip()]

    candles = load_candles_from_csv(csv_path)
    strategies = build_strategies(strategy_keys, include_disabled=args.include_disabled)

    engine = BacktestEngine(warmup_bars=args.warmup)
    reports = engine.run_strategies(strategies, candles)
    print_report_table(reports)

    if args.trades_out:
        output_path = Path(args.trades_out)
        export_trades(reports, output_path)
        print(f"\nTrades exported to: {output_path}")


if __name__ == "__main__":
    main()
