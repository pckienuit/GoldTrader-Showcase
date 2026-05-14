"""
run_backtest.py — CLI for GoldTrader5 backtester.

Usage:
  # Simple backtest on a CSV file:
  python run_backtest.py --m30 data/XAUUSD_M30.csv --h1 data/XAUUSD_H1.csv

  # Walk-forward mode:
  python run_backtest.py --m30 data/XAUUSD_M30.csv --h1 data/XAUUSD_H1.csv --walk-forward

  # With custom output directory:
  python run_backtest.py --m30 data/... --h1 data/... --out results/ --walk-forward

CSV format expected (from scripts/fetch_history.py):
  time,open,high,low,close,tick_volume,spread
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import pandas as pd

# ── Setup ─────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("run_backtest")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="GoldTrader5 Backtester",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--m30",          required=True, help="M30 OHLCV CSV file path")
    p.add_argument("--h1",           required=True, help="H1 OHLCV CSV file path")
    p.add_argument("--out",          default="results", help="Output directory (default: results/)")
    p.add_argument("--balance",      type=float, default=10000.0, help="Initial balance (default: 10000)")
    p.add_argument("--walk-forward", action="store_true", help="Enable 5-window walk-forward mode")
    p.add_argument("--symbol",       default="XAUUSDm", help="Symbol name for AccountAdapter (default: XAUUSDm)")
    p.add_argument("--spread-profile", default=None, help="Optional recorded spread CSV")
    p.add_argument("--fixed-risk",   type=float, default=None,
                   help="Use fixed risk %% (e.g. 0.01 for 1%%). Bypasses dynamic risk tiers.")
    return p.parse_args()


def load_csv(path: str, label: str) -> pd.DataFrame:
    """Load and validate OHLCV CSV."""
    if not Path(path).exists():
        logger.error("%s file not found: %s", label, path)
        sys.exit(1)

    df = pd.read_csv(path, parse_dates=["time"])
    required_cols = {"time", "open", "high", "low", "close", "tick_volume"}
    missing = required_cols - set(df.columns)
    if missing:
        logger.error("%s missing columns: %s", label, missing)
        sys.exit(1)

    # Ensure numeric
    for col in ["open", "high", "low", "close", "tick_volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Add spread column if missing (use 0 → SpreadModel will use fallback)
    if "spread" not in df.columns:
        df["spread"] = 0.0

    df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
    logger.info("%s loaded: %d bars (%s -> %s)", label, len(df), df["time"].iloc[0], df["time"].iloc[-1])
    return df


def make_adapter(symbol: str):
    """Create an AccountAdapter with live symbol info, or XAUUSD defaults for offline backtest."""
    from account_adapter import AccountAdapter

    adapter = AccountAdapter(symbol)

    # Check if MT5 module + terminal are available before attempting validate_at_startup
    mt5_connected = False
    try:
        import MetaTrader5 as mt5  # type: ignore
        if mt5.initialize():
            tick = mt5.symbol_info_tick(symbol)
            mt5_connected = tick is not None
            mt5.shutdown()
    except Exception:
        mt5_connected = False

    if mt5_connected:
        try:
            import MetaTrader5 as mt5  # type: ignore
            mt5.initialize()
            adapter.validate_at_startup()
            mt5.shutdown()
            logger.info("AccountAdapter: live symbol info loaded for %s", symbol)
        except (SystemExit, Exception) as exc:
            logger.warning("MT5 validate failed (%s) — using XAUUSD default params", exc)
            _apply_xauusd_defaults(adapter)
    else:
        logger.warning("MT5 not connected — using XAUUSD default params for offline backtest")
        _apply_xauusd_defaults(adapter)

    return adapter


def _apply_xauusd_defaults(adapter) -> None:
    """Apply conservative XAUUSD hardcoded defaults for offline (no-MT5) backtest.

    Exness XAUUSDm (mini):
      - 1 lot = 100 oz gold
      - tick_size = 0.01 USD
      - tick_value ≈ 1.0 USD per tick per lot  (100 oz × $0.01)
      - But for lot sizing with SL in price units (e.g. SL=2.0 USD away):
          lot = risk_amount / (sl_ticks * tick_value)
          sl_ticks = 2.0 / 0.01 = 200 ticks
          lot = (2000 * 0.01) / (200 * 1.0) = 0.10 lot  ✓
    """
    adapter.digits       = 2
    adapter.point        = 0.01
    adapter.tick_size    = 0.01
    adapter.tick_value   = 1.0      # $1 per tick (0.01 USD) per lot — correct for XAUUSD
    adapter.volume_min   = 0.01
    adapter.volume_max   = 500.0
    adapter.volume_step  = 0.01
    adapter.stops_level  = 30
    adapter._validated   = True


def main() -> None:
    args = parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load data
    df_m30 = load_csv(args.m30, "M30")
    df_h1  = load_csv(args.h1,  "H1")

    # Spread profile (optional)
    spread_profile = None
    if args.spread_profile:
        try:
            spread_profile = pd.read_csv(args.spread_profile, index_col=0)
            logger.info("Spread profile loaded from %s", args.spread_profile)
        except Exception as exc:
            logger.warning("Could not load spread profile: %s — using bar spread fallback", exc)

    # Build adapter
    adapter = make_adapter(args.symbol)

    if args.walk_forward:
        # ── Walk-forward mode ────────────────────────────────────────────────
        from backtest.walk_forward import WalkForwardValidator
        from backtest.report import BacktestReport, compute_metrics

        logger.info("Starting 5-window walk-forward backtest (balance=$%.0f, fixed_risk=%s)...",
                    args.balance, args.fixed_risk)
        validator = WalkForwardValidator(
            df_m30, df_h1, adapter, args.balance,
            fixed_risk_pct=args.fixed_risk,
        )
        wf_result = validator.run()

        # Export aggregate report
        report = BacktestReport(
            metrics=wf_result.aggregate,
            trades=wf_result.all_oos_trades,
        )
        report.to_csv(str(out_dir / "wf_equity_curve.csv"))
        report.to_json(str(out_dir / "wf_metrics.json"))

        # Per-window metrics
        import json
        pw_data = []
        for w in wf_result.per_window:
            pw_data.append({
                "window": w.window_idx,
                "oos_start": str(w.oos_start.date()),
                "oos_end":   str(w.oos_end.date()),
                "oos_trades": w.oos_trades,
                "profit_factor": w.metrics.profit_factor,
                "win_rate":      w.metrics.win_rate,
                "max_drawdown":  w.metrics.max_drawdown,
                "adequate":      w.adequate,
            })
        with open(out_dir / "wf_per_window.json", "w") as f:
            json.dump(pw_data, f, indent=2)

        logger.info("Walk-forward results saved to %s/", out_dir)
        sys.exit(0 if wf_result.passes_all_targets else 1)

    else:
        # ── Simple backtest ─────────────────────────────────────────────────
        from backtest.engine import BacktestEngine
        from backtest.report import make_report

        logger.info("Starting simple backtest on %d M30 bars...", len(df_m30))
        engine = BacktestEngine(
            df_m30=df_m30,
            df_h1=df_h1,
            adapter=adapter,
            initial_balance=args.balance,
            spread_profile=spread_profile,
            fixed_risk_pct=args.fixed_risk,
        )
        trades = engine.run()
        report = make_report(trades)
        report.print_summary()
        report.to_csv(str(out_dir / "equity_curve.csv"))
        report.to_json(str(out_dir / "metrics.json"))

        logger.info("Results saved to %s/", out_dir)
        sys.exit(0 if report.metrics.passes_all() else 1)


if __name__ == "__main__":
    main()
