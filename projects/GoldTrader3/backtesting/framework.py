from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

import pandas as pd

from analysis.indicators import prepare_indicators
from analysis.market_classifier import MarketClassifier
from strategies.base_strategy import BaseStrategy, Signal


@dataclass
class BacktestTrade:
    strategy_name: str
    action: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    sl_price: float
    tp_price: float
    pnl_points: float
    result: str


@dataclass
class BacktestReport:
    strategy_name: str
    total_trades: int
    win_rate: float
    net_points: float
    max_drawdown_points: float
    trades: List[BacktestTrade]


class BacktestEngine:
    """Small OHLC-based backtesting engine for strategy signal logic validation."""

    def __init__(
        self,
        classifier: Optional[MarketClassifier] = None,
        warmup_bars: int = 60,
    ):
        self.classifier = classifier or MarketClassifier()
        self.warmup_bars = warmup_bars

    def run_strategy(self, strategy: BaseStrategy, candles: pd.DataFrame) -> BacktestReport:
        df = self._prepare_history(candles)
        open_trade: Optional[dict] = None
        closed_trades: List[BacktestTrade] = []

        start_idx = max(self.warmup_bars, 2)
        for i in range(start_idx, len(df)):
            history = df.iloc[: i + 1]
            bar = df.iloc[i]

            if open_trade is not None:
                closed = self._try_close_trade(open_trade, bar)
                if closed is not None:
                    closed_trades.append(closed)
                    open_trade = None
                continue

            market_class = self.classifier.classify(history)
            if not strategy.should_activate(market_class):
                continue

            signal = strategy.analyze(history, market_class)
            if signal is None or signal.action not in ("BUY", "SELL"):
                continue

            open_trade = self._open_trade(signal, bar)

        if open_trade is not None:
            last_bar = df.iloc[-1]
            closed_trades.append(self._force_close_trade(open_trade, last_bar))

        return self._build_report(strategy.name, closed_trades)

    def run_strategies(self, strategies: Iterable[BaseStrategy], candles: pd.DataFrame) -> Dict[str, BacktestReport]:
        reports: Dict[str, BacktestReport] = {}
        for strategy in strategies:
            reports[strategy.name] = self.run_strategy(strategy, candles)
        return reports

    def _prepare_history(self, candles: pd.DataFrame) -> pd.DataFrame:
        required = {"time", "open", "high", "low", "close", "volume"}
        missing = required.difference(candles.columns)
        if missing:
            raise ValueError(f"Missing required columns for backtest: {sorted(missing)}")

        df = candles.copy()
        df["time"] = pd.to_datetime(df["time"])
        df = prepare_indicators(df)
        return df.dropna().reset_index(drop=True)

    def _open_trade(self, signal: Signal, bar: pd.Series) -> dict:
        entry_price = float(bar["close"])
        if signal.action == "BUY":
            sl_price = entry_price - float(signal.sl_points)
            tp_price = entry_price + float(signal.tp_points)
        else:
            sl_price = entry_price + float(signal.sl_points)
            tp_price = entry_price - float(signal.tp_points)

        return {
            "strategy_name": signal.strategy_name,
            "action": signal.action,
            "entry_time": pd.to_datetime(bar["time"]),
            "entry_price": entry_price,
            "sl_price": sl_price,
            "tp_price": tp_price,
        }

    def _try_close_trade(self, trade: dict, bar: pd.Series) -> Optional[BacktestTrade]:
        high = float(bar["high"])
        low = float(bar["low"])
        action = trade["action"]

        if action == "BUY":
            sl_hit = low <= trade["sl_price"]
            tp_hit = high >= trade["tp_price"]
            if not sl_hit and not tp_hit:
                return None

            # Conservative tie-break on OHLC data: if both hit in same bar, treat as SL first.
            exit_price = trade["sl_price"] if sl_hit else trade["tp_price"]
            pnl_points = exit_price - trade["entry_price"]
        else:
            sl_hit = high >= trade["sl_price"]
            tp_hit = low <= trade["tp_price"]
            if not sl_hit and not tp_hit:
                return None

            exit_price = trade["sl_price"] if sl_hit else trade["tp_price"]
            pnl_points = trade["entry_price"] - exit_price

        return BacktestTrade(
            strategy_name=trade["strategy_name"],
            action=action,
            entry_time=trade["entry_time"],
            exit_time=pd.to_datetime(bar["time"]),
            entry_price=float(trade["entry_price"]),
            exit_price=float(exit_price),
            sl_price=float(trade["sl_price"]),
            tp_price=float(trade["tp_price"]),
            pnl_points=float(pnl_points),
            result="win" if pnl_points > 0 else "loss",
        )

    def _force_close_trade(self, trade: dict, bar: pd.Series) -> BacktestTrade:
        exit_price = float(bar["close"])
        if trade["action"] == "BUY":
            pnl_points = exit_price - trade["entry_price"]
        else:
            pnl_points = trade["entry_price"] - exit_price

        return BacktestTrade(
            strategy_name=trade["strategy_name"],
            action=trade["action"],
            entry_time=trade["entry_time"],
            exit_time=pd.to_datetime(bar["time"]),
            entry_price=float(trade["entry_price"]),
            exit_price=exit_price,
            sl_price=float(trade["sl_price"]),
            tp_price=float(trade["tp_price"]),
            pnl_points=float(pnl_points),
            result="win" if pnl_points > 0 else "loss",
        )

    def _build_report(self, strategy_name: str, trades: List[BacktestTrade]) -> BacktestReport:
        total = len(trades)
        if total == 0:
            return BacktestReport(
                strategy_name=strategy_name,
                total_trades=0,
                win_rate=0.0,
                net_points=0.0,
                max_drawdown_points=0.0,
                trades=[],
            )

        wins = sum(1 for t in trades if t.pnl_points > 0)
        net_points = float(sum(t.pnl_points for t in trades))
        win_rate = float((wins / total) * 100)

        equity_curve = []
        running = 0.0
        for trade in trades:
            running += trade.pnl_points
            equity_curve.append(running)

        peak = equity_curve[0]
        max_dd = 0.0
        for value in equity_curve:
            peak = max(peak, value)
            max_dd = max(max_dd, peak - value)

        return BacktestReport(
            strategy_name=strategy_name,
            total_trades=total,
            win_rate=round(win_rate, 2),
            net_points=round(net_points, 5),
            max_drawdown_points=round(float(max_dd), 5),
            trades=trades,
        )
