import numpy as np
import pandas as pd

from backtesting.framework import BacktestEngine
from strategies.base_strategy import BaseStrategy, Signal


class StubClassifier:
    def classify(self, _df):
        return {
            "market_state": "weak_trend",
            "fuzzy_confidence": 0.8,
            "ensemble_bias": "normal",
            "is_sideway": False,
        }


class OneShotBuyStrategy(BaseStrategy):
    def __init__(self, name: str = "OneShot"):
        super().__init__(name, {"enabled": True, "timeframe": "M1"})
        self._fired = False

    def should_activate(self, market_classification: dict) -> bool:
        return market_classification.get("market_state") in {"weak_trend", "strong_trend"}

    def analyze(self, df: pd.DataFrame, market_classification: dict):
        if self._fired or len(df) < 80:
            return None
        self._fired = True
        price = float(df.iloc[-1]["close"])
        return Signal(
            action="BUY",
            price=price,
            sl_points=1.0,
            tp_points=1.0,
            strategy_name=self.name,
            confidence=market_classification.get("fuzzy_confidence", 1.0),
        )


def _history_df(rows: int = 160) -> pd.DataFrame:
    times = pd.date_range("2025-01-01", periods=rows, freq="min")
    trend = np.linspace(1995.0, 2005.0, rows)

    df = pd.DataFrame(
        {
            "time": times,
            "open": trend,
            "high": trend + 0.5,
            "low": trend - 0.5,
            "close": trend + 0.1,
            "volume": np.full(rows, 120),
        }
    )

    # Ensure future bars after signal can hit TP.
    df.loc[df.index[90:95], "high"] += 2.0
    return df


def test_backtest_engine_runs_single_strategy():
    engine = BacktestEngine(classifier=StubClassifier(), warmup_bars=60)
    strategy = OneShotBuyStrategy("TestAlpha")

    report = engine.run_strategy(strategy, _history_df())

    assert report.strategy_name == "TestAlpha"
    assert report.total_trades == 1
    assert report.net_points > 0
    assert report.win_rate == 100.0


def test_backtest_engine_runs_multiple_strategies():
    engine = BacktestEngine(classifier=StubClassifier(), warmup_bars=60)
    strategies = [OneShotBuyStrategy("Alpha"), OneShotBuyStrategy("Beta")]

    reports = engine.run_strategies(strategies, _history_df())

    assert set(reports.keys()) == {"Alpha", "Beta"}
    assert reports["Alpha"].total_trades == 1
    assert reports["Beta"].total_trades == 1
