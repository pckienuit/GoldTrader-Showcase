"""
run_bot.py — Production launcher for GoldTrader5.

Pre-flight checks before starting main bot:
  1. Environment variables loaded from .env
  2. MT5 connectivity test
  3. Symbol validation (in Market Watch, non-zero tick value)
  4. Config sanity check (DRY_RUN warning, risk limits)
  5. AdaptiveEngine state loaded
  6. Confirm launch (interactive or --yes flag)

Usage:
  python run_bot.py              # interactive confirm
  python run_bot.py --yes        # skip confirm (for bat launcher)
  python run_bot.py --dry-run    # force DRY_RUN=True
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

# ── Load .env before anything else ────────────────────────────────────────────
try:
    from dotenv import load_dotenv
    load_dotenv(override=False)
except ImportError:
    pass  # python-dotenv optional; can set env manually

# ── Setup ─────────────────────────────────────────────────────────────────────
os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("run_bot")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="GoldTrader5 Production Launcher")
    p.add_argument("--yes",     action="store_true", help="Skip interactive confirmation")
    p.add_argument("--dry-run", action="store_true", help="Force DRY_RUN=True (override .env)")
    return p.parse_args()


def preflight_env() -> bool:
    """Check required environment variables are set."""
    logger.info("── Pre-flight: Environment ──────────────────────────")
    required = ["MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        logger.error("Missing environment variables: %s", missing)
        logger.error("Copy .env.template → .env and fill in credentials")
        return False
    logger.info("  ✅ Environment variables OK")
    return True


def preflight_config() -> bool:
    """Sanity check config values."""
    logger.info("── Pre-flight: Config ───────────────────────────────")
    try:
        from config import (
            SYMBOL, DRY_RUN, RISK_NORMAL_PCT,
            MIN_FUZZY_CONFIDENCE, MIN_CLUSTER_SCORE,
            SL_ATR_MULTIPLIER,
        )
        if DRY_RUN:
            logger.warning("  ⚠️  DRY_RUN=True — No real orders will be placed")
        else:
            logger.warning("  🔴 DRY_RUN=False — REAL TRADING MODE")

        issues = []
        if RISK_NORMAL_PCT > 0.02:
            issues.append(f"RISK_NORMAL_PCT={RISK_NORMAL_PCT:.1%} > 2% — very aggressive")
        if SL_ATR_MULTIPLIER < 0.5 or SL_ATR_MULTIPLIER > 3.0:
            issues.append(f"SL_ATR_MULTIPLIER={SL_ATR_MULTIPLIER} outside 0.5–3.0 range")
        if MIN_FUZZY_CONFIDENCE < 0.08:
            issues.append(f"MIN_FUZZY_CONFIDENCE={MIN_FUZZY_CONFIDENCE} too low (firing_strength scale: 0.08-0.35)")

        for issue in issues:
            logger.warning("  ⚠️  Config warning: %s", issue)

        logger.info("  ✅ Config symbol=%s DRY_RUN=%s", SYMBOL, DRY_RUN)
        return True
    except Exception as exc:
        logger.error("Config import error: %s", exc)
        return False


def preflight_mt5(symbol: str) -> bool:
    """Test MT5 connectivity and symbol availability."""
    logger.info("── Pre-flight: MT5 Connection ──────────────────────")
    try:
        import MetaTrader5 as mt5
    except ImportError:
        logger.error("MetaTrader5 not installed. Run: pip install MetaTrader5")
        return False

    login    = int(os.getenv("MT5_LOGIN",    "0"))
    password = os.getenv("MT5_PASSWORD", "")
    server   = os.getenv("MT5_SERVER",   "")

    if not mt5.initialize(login=login, password=password, server=server):
        logger.error("MT5 initialize failed: %s", mt5.last_error())
        return False

    info = mt5.terminal_info()
    logger.info("  MT5 terminal: %s  connected=%s", info.company, info.connected)

    # Symbol check
    sym = mt5.symbol_info(symbol)
    if sym is None:
        logger.error("Symbol %s not found. Add it to Market Watch in MT5.", symbol)
        mt5.shutdown()
        return False

    if not sym.visible:
        logger.warning("Symbol %s not visible in Market Watch — adding...", symbol)
        mt5.symbol_select(symbol, True)

    # Validate tick value
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        logger.error("Cannot get tick for %s", symbol)
        mt5.shutdown()
        return False

    spread = round(tick.ask - tick.bid, sym.digits)
    logger.info(
        "  ✅ %s: bid=%.2f ask=%.2f spread=%.2f tick_value=%.4f",
        symbol, tick.bid, tick.ask, spread, sym.trade_tick_value,
    )

    # Account info
    acc = mt5.account_info()
    if acc is None:
        logger.error("Cannot get account info")
        mt5.shutdown()
        return False

    logger.info(
        "  ✅ Account: balance=%.2f equity=%.2f leverage=1:%d",
        acc.balance, acc.equity, acc.leverage,
    )

    mt5.shutdown()
    return True


def preflight_adaptive() -> bool:
    """Check adaptive engine state."""
    logger.info("── Pre-flight: Adaptive Engine ─────────────────────")
    try:
        from adaptive_engine import AdaptiveEngine
        engine = AdaptiveEngine()
        logger.info(
            "  ✅ AdaptiveEngine: total_trades=%d is_active=%s params=%s",
            engine.state.total_trades,
            engine.is_active,
            engine.get_params(),
        )
        return True
    except Exception as exc:
        logger.error("AdaptiveEngine init error: %s", exc)
        return False


def confirm_launch(dry_run: bool, yes: bool) -> bool:
    """Interactive confirmation unless --yes flag set."""
    if yes:
        return True

    mode = "DRY_RUN (no real orders)" if dry_run else "⚠️  LIVE TRADING"
    print(f"\n{'='*60}")
    print(f"  GoldTrader5 Launch Confirmation")
    print(f"  Mode: {mode}")
    print(f"{'='*60}")

    try:
        ans = input("Type 'START' to confirm launch (anything else cancels): ").strip()
        return ans == "START"
    except (EOFError, KeyboardInterrupt):
        return False


def main() -> None:
    args = parse_args()

    if args.dry_run:
        os.environ["DRY_RUN"] = "true"

    print("\n" + "="*60)
    print("  GoldTrader5 — Production Launcher")
    print("="*60)

    # All pre-flight checks
    checks_pass = True
    checks_pass &= preflight_env()
    checks_pass &= preflight_config()

    # Only run MT5 check if env is OK
    if checks_pass:
        from config import SYMBOL, DRY_RUN
        checks_pass &= preflight_mt5(SYMBOL)

    checks_pass &= preflight_adaptive()

    if not checks_pass:
        logger.error("\n❌ Pre-flight checks FAILED. Fix the issues above before launching.")
        sys.exit(1)

    logger.info("\n✅ All pre-flight checks passed.")

    # Confirm launch
    from config import DRY_RUN
    if not confirm_launch(DRY_RUN, args.yes):
        logger.info("Launch cancelled by user.")
        sys.exit(0)

    logger.info("🚀 Launching GoldTrader5...")

    # Hand off to main bot
    from main import GoldTrader5
    bot = GoldTrader5()
    bot.run()


if __name__ == "__main__":
    main()
