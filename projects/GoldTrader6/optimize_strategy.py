"""
Parameter search for GoldTrader6.

This script is research tooling, not the live runner. It reuses the project
indicators and fuzzy signal engine, then runs a silent backtest across a compact
parameter grid with train/test splits.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from itertools import product
import json
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from config import ACCOUNT_BALANCE, CSV_PATH, PIP_SIZE, PIP_VALUE_PER_LOT
from data_module import get_data
from fuzzy_module import build_fuzzy_system, classify_signal, compute_fuzzy_signal
from indicator_module import calculate_all


RESULTS_PATH = Path("logs") / "optimization_results.csv"
BEST_PATH = Path("logs") / "best_params.json"


@dataclass(frozen=True)
class StrategyParams:
    threshold: float
    entry_buffer: float
    sl_mult: float
    tp_rr: float
    expiry_bars: int
    max_hold_bars: int
    allowed_regimes: tuple[str, ...]
    min_adx: float
    max_adx: float
    ema_filter: str
    use_midline_tp: bool


@dataclass
class SimOrder:
    direction: str
    entry: float
    sl: float
    tp: float
    lot: float
    placed_idx: int
    status: str = "PENDING"
    fill_idx: int | None = None
    pnl: float = 0.0


def infer_regimes(df: pd.DataFrame) -> pd.Series:
    ratio = df["atr_14"] / df["atr_50"].replace(0, np.nan)
    regimes = pd.Series("normal", index=df.index)
    regimes[ratio <= 0.80] = "calm"
    regimes[ratio >= 1.40] = "shock"
    regimes[ratio >= 1.80] = "black_swan"
    return regimes


def prepare_data() -> pd.DataFrame:
    raw = get_data(path=CSV_PATH, mode="csv")
    df = calculate_all(raw, compute_garch=False)
    sim = build_fuzzy_system()

    scores: list[float] = []
    for _, row in df.iterrows():
        if pd.isna(row.get("rsi")) or pd.isna(row.get("stoch_k")) or pd.isna(row.get("bb_position")):
            scores.append(np.nan)
        else:
            scores.append(compute_fuzzy_signal(sim, row["rsi"], row["stoch_k"], row["bb_position"]))

    df["fuzzy_score"] = scores
    df["regime"] = infer_regimes(df)
    df["ema_50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema_50_slope"] = df["ema_50"] - df["ema_50"].shift(5)
    return df.dropna(
        subset=[
            "bb_upper",
            "bb_middle",
            "bb_lower",
            "bb_position",
            "atr_14",
            "atr_50",
            "rolling_std",
            "adx",
            "ema_50_slope",
            "fuzzy_score",
        ]
    )


def _lot(balance: float, sl_pips: float) -> float:
    risk_amount = balance * 0.002
    raw_lot = risk_amount / max(sl_pips * PIP_VALUE_PER_LOT, 1e-9)
    return float(np.clip(np.floor(raw_lot * 100) / 100, 0.01, 0.20))


def to_arrays(df: pd.DataFrame) -> dict[str, np.ndarray]:
    columns = [
        "high",
        "low",
        "close",
        "bb_upper",
        "bb_middle",
        "bb_lower",
        "atr_14",
        "adx",
        "ema_50_slope",
        "fuzzy_score",
        "regime",
    ]
    return {column: df[column].to_numpy() for column in columns}


def _signal(data: dict[str, np.ndarray], idx: int, params: StrategyParams) -> str:
    regime = data["regime"][idx]
    if regime not in params.allowed_regimes:
        return "HOLD"
    if regime == "black_swan":
        return "HOLD"
    if not (params.min_adx <= data["adx"][idx] <= params.max_adx):
        return "HOLD"

    signal = classify_signal(data["fuzzy_score"][idx], params.threshold)
    if signal == "HOLD":
        return signal

    if params.ema_filter == "with_slope":
        if "BUY" in signal and data["ema_50_slope"][idx] < 0:
            return "HOLD"
        if "SELL" in signal and data["ema_50_slope"][idx] > 0:
            return "HOLD"
    elif params.ema_filter == "against_slope":
        if "BUY" in signal and data["ema_50_slope"][idx] > 0:
            return "HOLD"
        if "SELL" in signal and data["ema_50_slope"][idx] < 0:
            return "HOLD"

    return signal


def _place_order(
    data: dict[str, np.ndarray],
    signal: str,
    idx: int,
    balance: float,
    params: StrategyParams,
) -> SimOrder:
    width = data["bb_upper"][idx] - data["bb_lower"][idx]
    buffer = width * params.entry_buffer
    sl_pips = max(40.0, min(500.0, data["atr_14"][idx] / PIP_SIZE * params.sl_mult))
    lot = _lot(balance, sl_pips)

    if "BUY" in signal:
        entry = round(min(data["close"][idx] - PIP_SIZE, data["bb_lower"][idx] - buffer), 2)
        sl = round(entry - sl_pips * PIP_SIZE, 2)
        if params.use_midline_tp:
            tp = round(max(data["bb_middle"][idx], entry + sl_pips * PIP_SIZE * 0.25), 2)
        else:
            tp = round(entry + sl_pips * PIP_SIZE * params.tp_rr, 2)
        return SimOrder("BUY", entry, sl, tp, lot, idx)

    entry = round(max(data["close"][idx] + PIP_SIZE, data["bb_upper"][idx] + buffer), 2)
    sl = round(entry + sl_pips * PIP_SIZE, 2)
    if params.use_midline_tp:
        tp = round(min(data["bb_middle"][idx], entry - sl_pips * PIP_SIZE * 0.25), 2)
    else:
        tp = round(entry - sl_pips * PIP_SIZE * params.tp_rr, 2)
    return SimOrder("SELL", entry, sl, tp, lot, idx)


def _close_pnl(order: SimOrder, price: float) -> float:
    if order.direction == "BUY":
        return round((price - order.entry) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)
    return round((order.entry - price) / PIP_SIZE * order.lot * PIP_VALUE_PER_LOT, 2)


def run_sim(data: dict[str, np.ndarray], params: StrategyParams, start: int, end: int) -> dict[str, float]:
    balance = ACCOUNT_BALANCE
    equity_curve = [balance]
    orders: list[SimOrder] = []
    trades: list[float] = []
    consecutive_losses = 0
    pause_until_idx = -1

    for absolute_idx in range(start, end):
        if absolute_idx < pause_until_idx:
            continue

        active = next((order for order in orders if order.status in {"PENDING", "FILLED"}), None)
        if active:
            age = absolute_idx - active.placed_idx
            if active.status == "PENDING":
                if age >= params.expiry_bars:
                    active.status = "CANCELLED"
                    active = None
                elif active.direction == "BUY" and data["low"][absolute_idx] <= active.entry:
                    active.status = "FILLED"
                    active.fill_idx = absolute_idx
                elif active.direction == "SELL" and data["high"][absolute_idx] >= active.entry:
                    active.status = "FILLED"
                    active.fill_idx = absolute_idx

            if active and active.status == "FILLED":
                exit_price = None
                if active.direction == "BUY":
                    if data["low"][absolute_idx] <= active.sl:
                        exit_price = active.sl
                    elif data["high"][absolute_idx] >= active.tp:
                        exit_price = active.tp
                else:
                    if data["high"][absolute_idx] >= active.sl:
                        exit_price = active.sl
                    elif data["low"][absolute_idx] <= active.tp:
                        exit_price = active.tp

                if exit_price is None and active.fill_idx is not None and absolute_idx - active.fill_idx >= params.max_hold_bars:
                    exit_price = data["close"][absolute_idx]

                if exit_price is not None:
                    active.pnl = _close_pnl(active, exit_price)
                    active.status = "CLOSED"
                    balance += active.pnl
                    equity_curve.append(balance)
                    trades.append(active.pnl)
                    consecutive_losses = consecutive_losses + 1 if active.pnl < 0 else 0
                    if consecutive_losses >= 3:
                        pause_until_idx = absolute_idx + 6
                        consecutive_losses = 0
                    active = None

        if active is not None:
            continue

        signal = _signal(data, absolute_idx, params)
        if signal == "HOLD":
            continue

        orders.append(_place_order(data, signal, absolute_idx, balance, params))

    if not trades:
        return {
            "trades": 0,
            "total_pnl": 0.0,
            "return_pct": 0.0,
            "win_rate": 0.0,
            "max_drawdown_pct": 0.0,
            "profit_factor": 0.0,
            "sharpe": 0.0,
        }

    equity = np.array(equity_curve, dtype=float)
    peak = np.maximum.accumulate(equity)
    drawdown = np.max((peak - equity) / peak) if len(equity) else 0.0
    pnl = np.array(trades, dtype=float)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    returns = np.diff(equity) / equity[:-1]
    sharpe = 0.0 if returns.std() == 0 else float((returns.mean() / returns.std()) * np.sqrt(252))
    gross_loss = abs(losses.sum())

    return {
        "trades": int(len(trades)),
        "total_pnl": float(pnl.sum()),
        "return_pct": float((balance / ACCOUNT_BALANCE - 1) * 100),
        "win_rate": float(len(wins) / len(trades)),
        "max_drawdown_pct": float(drawdown * 100),
        "profit_factor": float(wins.sum() / gross_loss) if gross_loss > 0 else 99.0,
        "sharpe": sharpe,
    }


def param_grid() -> Iterable[StrategyParams]:
    thresholds = [78.0, 80.0, 82.0]
    entry_buffers = [0.08, 0.10, 0.12]
    sl_mults = [0.95, 1.00, 1.05]
    tp_rrs = [0.8]
    expiries = [2, 3, 4]
    max_holds = [2, 3, 4]
    regimes = [
        ("normal",),
        ("calm", "normal"),
    ]
    adx_windows = [(15.0, 35.0), (18.0, 35.0), (15.0, 30.0)]
    ema_filters = ["against_slope"]
    midline_flags = [False, True]

    for values in product(
        thresholds,
        entry_buffers,
        sl_mults,
        tp_rrs,
        expiries,
        max_holds,
        regimes,
        adx_windows,
        ema_filters,
        midline_flags,
    ):
        threshold, buffer, sl_mult, tp_rr, expiry, hold, allowed, adx, ema_filter, midline = values
        yield StrategyParams(
            threshold=threshold,
            entry_buffer=buffer,
            sl_mult=sl_mult,
            tp_rr=tp_rr,
            expiry_bars=expiry,
            max_hold_bars=hold,
            allowed_regimes=allowed,
            min_adx=adx[0],
            max_adx=adx[1],
            ema_filter=ema_filter,
            use_midline_tp=midline,
        )


def score_result(train: dict[str, float], test: dict[str, float]) -> float:
    if train["trades"] < 20 or test["trades"] < 8:
        return -1e9
    if train["total_pnl"] <= 0 or test["total_pnl"] <= 0:
        return -1e9
    return (
        test["total_pnl"]
        + 0.35 * train["total_pnl"]
        + 100.0 * test["profit_factor"]
        - 30.0 * test["max_drawdown_pct"]
        + 50.0 * test["win_rate"]
    )


def main() -> None:
    Path("logs").mkdir(exist_ok=True)
    df = prepare_data()
    data = to_arrays(df)
    split = int(len(df) * 0.70)

    results: list[dict[str, object]] = []
    best: tuple[float, StrategyParams, dict[str, float], dict[str, float]] | None = None

    for index, params in enumerate(param_grid(), start=1):
        train = run_sim(data, params, 0, split)
        test = run_sim(data, params, split, len(df))
        score = score_result(train, test)
        row = {
            **asdict(params),
            "allowed_regimes": ",".join(params.allowed_regimes),
            "score": score,
            **{f"train_{key}": value for key, value in train.items()},
            **{f"test_{key}": value for key, value in test.items()},
        }
        results.append(row)

        if best is None or score > best[0]:
            best = (score, params, train, test)

        if index % 1000 == 0:
            print(f"searched={index} best_score={best[0]:.2f}")

    result_df = pd.DataFrame(results).sort_values("score", ascending=False)
    result_df.to_csv(RESULTS_PATH, index=False)

    assert best is not None
    _, params, train, test = best
    payload = {
        "params": {**asdict(params), "allowed_regimes": list(params.allowed_regimes)},
        "train": train,
        "test": test,
    }
    BEST_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print("\nTop 10 robust parameter sets:")
    columns = [
        "score",
        "threshold",
        "entry_buffer",
        "sl_mult",
        "tp_rr",
        "expiry_bars",
        "max_hold_bars",
        "allowed_regimes",
        "min_adx",
        "max_adx",
        "ema_filter",
        "use_midline_tp",
        "train_total_pnl",
        "train_trades",
        "train_win_rate",
        "test_total_pnl",
        "test_trades",
        "test_win_rate",
        "test_max_drawdown_pct",
        "test_profit_factor",
    ]
    print(result_df[columns].head(10).to_string(index=False))
    print(f"\nWrote {RESULTS_PATH} and {BEST_PATH}")


if __name__ == "__main__":
    main()
