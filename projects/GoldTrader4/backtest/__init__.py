"""
backtest — MS-FQTS Backtest Package
====================================
Public API:
    from backtest import BacktestConfig, BacktestEngine, generate_report
"""
from backtest.engine import (
    BacktestConfig,
    BacktestEngine,
    BacktestPositionManager,
    BacktestDataLoader,
    SimulatedPosition,
    TradeRecord,
)
from backtest.report import (
    generate_report,
    compute_metrics,
    export_trades_csv,
    export_equity_csv,
)

__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestPositionManager",
    "BacktestDataLoader",
    "SimulatedPosition",
    "TradeRecord",
    "generate_report",
    "compute_metrics",
    "export_trades_csv",
    "export_equity_csv",
]
