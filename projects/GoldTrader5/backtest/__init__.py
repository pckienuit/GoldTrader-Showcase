"""
backtest package — Walk-forward backtesting for GoldTrader5.

Exports:
  BacktestEngine, WalkForwardValidator, BacktestReport, compute_metrics
"""

from backtest.engine import BacktestEngine
from backtest.walk_forward import WalkForwardValidator
from backtest.report import BacktestReport, compute_metrics

__all__ = [
    "BacktestEngine",
    "WalkForwardValidator",
    "BacktestReport",
    "compute_metrics",
]
