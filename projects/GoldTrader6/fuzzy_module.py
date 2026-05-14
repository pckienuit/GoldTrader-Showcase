"""
Fuzzy mean-reversion signal engine for XAU/USD M5.

The project originally targeted scikit-fuzzy, but this implementation keeps the
same public API with a small deterministic Mamdani-style rule evaluator. That
makes the trading loop usable even when scikit-fuzzy is not installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from config import CONSENSUS_THRESHOLD


MembershipFn = Callable[[float], float]


def trimf(x: float, points: tuple[float, float, float]) -> float:
    """Triangular membership function."""
    a, b, c = points
    if x <= a or x >= c:
        return 0.0
    if x == b:
        return 1.0
    if x < b:
        return float((x - a) / (b - a)) if b != a else 1.0
    return float((c - x) / (c - b)) if c != b else 1.0


def left_trimf(x: float, points: tuple[float, float, float]) -> float:
    """Left-shoulder triangle, e.g. [0, 0, 35]."""
    a, b, c = points
    if x <= b:
        return 1.0
    if x >= c:
        return 0.0
    return float((c - x) / (c - b))


def right_trimf(x: float, points: tuple[float, float, float]) -> float:
    """Right-shoulder triangle, e.g. [65, 100, 100]."""
    a, b, c = points
    if x <= a:
        return 0.0
    if x >= b:
        return 1.0
    return float((x - a) / (b - a))


def trapmf(x: float, points: tuple[float, float, float, float]) -> float:
    """Trapezoidal membership function."""
    a, b, c, d = points
    if x <= a or x >= d:
        return 0.0
    if b <= x <= c:
        return 1.0
    if x < b:
        return float((x - a) / (b - a)) if b != a else 1.0
    return float((d - x) / (d - c)) if d != c else 1.0


@dataclass(frozen=True)
class FuzzyRule:
    labels: tuple[str, ...]
    output: str


@dataclass(frozen=True)
class FuzzySystem:
    rules: tuple[FuzzyRule, ...]


OUTPUT_VALUES = {
    "strong_sell": -100.0,
    "sell": -80.0,
    "hold": 0.0,
    "buy": 80.0,
    "strong_buy": 100.0,
}


def _memberships(rsi_val: float, stoch_val: float, bb_pos: float) -> dict[str, float]:
    rsi_val = float(np.clip(rsi_val, 0.0, 100.0))
    stoch_val = float(np.clip(stoch_val, 0.0, 100.0))
    bb_pos = float(np.clip(bb_pos, -0.5, 1.5))

    return {
        "rsi_oversold": left_trimf(rsi_val, (0.0, 0.0, 35.0)),
        "rsi_neutral": trimf(rsi_val, (25.0, 50.0, 75.0)),
        "rsi_overbought": right_trimf(rsi_val, (65.0, 100.0, 100.0)),
        "stoch_oversold": left_trimf(stoch_val, (0.0, 0.0, 25.0)),
        "stoch_neutral": trimf(stoch_val, (15.0, 50.0, 85.0)),
        "stoch_overbought": right_trimf(stoch_val, (75.0, 100.0, 100.0)),
        "bb_below_lower": trapmf(bb_pos, (-0.5, -0.5, 0.0, 0.20)),
        "bb_inside": trimf(bb_pos, (0.0, 0.5, 1.0)),
        "bb_above_upper": trapmf(bb_pos, (0.80, 1.0, 1.5, 1.5)),
    }


def build_fuzzy_system() -> FuzzySystem:
    """
    Build the mean-reversion rule base described in fuzzy-trading-system.md.
    """
    rules = (
        FuzzyRule(("rsi_oversold", "stoch_oversold", "bb_below_lower"), "strong_buy"),
        FuzzyRule(("rsi_oversold", "stoch_oversold"), "buy"),
        FuzzyRule(("rsi_overbought", "stoch_overbought", "bb_above_upper"), "strong_sell"),
        FuzzyRule(("rsi_overbought", "stoch_overbought"), "sell"),
        FuzzyRule(("rsi_neutral", "stoch_neutral"), "hold"),
        FuzzyRule(("rsi_oversold", "bb_below_lower"), "buy"),
        FuzzyRule(("stoch_oversold", "bb_below_lower"), "buy"),
        FuzzyRule(("rsi_overbought", "bb_above_upper"), "sell"),
        FuzzyRule(("stoch_overbought", "bb_above_upper"), "sell"),
        FuzzyRule(("rsi_neutral", "bb_inside"), "hold"),
        FuzzyRule(("stoch_neutral", "bb_inside"), "hold"),
    )
    return FuzzySystem(rules=rules)


def compute_fuzzy_signal(
    sim: FuzzySystem,
    rsi_val: float,
    stoch_k_val: float,
    bb_pos_val: float,
) -> float:
    """
    Compute a defuzzified signal in [-100, 100].

    Positive values are buy/reversion-up signals. Negative values are
    sell/reversion-down signals. A zero value is a safe hold default.
    """
    memberships = _memberships(rsi_val, stoch_k_val, bb_pos_val)
    weighted_sum = 0.0
    total_strength = 0.0

    for rule in sim.rules:
        strength = min(memberships[label] for label in rule.labels)
        if strength <= 0:
            continue
        weighted_sum += strength * OUTPUT_VALUES[rule.output]
        total_strength += strength

    if total_strength <= 0:
        return 0.0
    return float(np.clip(weighted_sum / total_strength, -100.0, 100.0))


def classify_signal(score: float, threshold: float = CONSENSUS_THRESHOLD) -> str:
    """
    Convert a numeric signal into an action.

    The spec says to trade only when abs(signal) > 80, so equality stays HOLD.
    """
    if score > threshold:
        return "STRONG_BUY" if score >= 90 else "BUY"
    if score < -threshold:
        return "STRONG_SELL" if score <= -90 else "SELL"
    return "HOLD"


def run_fuzzy_on_dataframe(
    df,
    sim: FuzzySystem,
    threshold: float = CONSENSUS_THRESHOLD,
):
    """
    Apply the fuzzy engine over a DataFrame with rsi, stoch_k, and bb_position.
    """
    import pandas as pd

    scores = []
    signals = []

    for _, row in df.iterrows():
        values = [row.get("rsi"), row.get("stoch_k"), row.get("bb_position")]
        if any(pd.isna(v) for v in values):
            scores.append(np.nan)
            signals.append("WARMUP")
            continue

        score = compute_fuzzy_signal(sim, row["rsi"], row["stoch_k"], row["bb_position"])
        scores.append(score)
        signals.append(classify_signal(score, threshold))

    result = df.copy()
    result["fuzzy_score"] = scores
    result["fuzzy_signal"] = signals
    return result


if __name__ == "__main__":
    print("=" * 60)
    print("  fuzzy_module.py -- Self Test")
    print("=" * 60)

    system = build_fuzzy_system()
    test_cases = [
        ("Extreme Oversold", 20, 10, -0.10, "BUY"),
        ("Lower-band Exhaustion", 25, 15, 0.05, "BUY"),
        ("Neutral", 50, 50, 0.50, "HOLD"),
        ("Upper-band Exhaustion", 75, 88, 0.95, "SELL"),
        ("Extreme Overbought", 85, 95, 1.10, "SELL"),
        ("RSI only oversold", 25, 50, 0.50, "HOLD"),
    ]

    all_passed = True
    print(f"\n{'Case':<24} {'RSI':>5} {'Stoch':>6} {'BB':>6} {'Score':>8} {'Signal':<12} Expected")
    print("-" * 82)
    for label, rsi_v, stoch_v, bb_v, expected in test_cases:
        score = compute_fuzzy_signal(system, rsi_v, stoch_v, bb_v)
        signal = classify_signal(score)
        ok = expected == "HOLD" and signal == "HOLD" or expected in signal
        all_passed = all_passed and ok
        status = "OK" if ok else "FAIL"
        print(f"{label:<24} {rsi_v:>5.0f} {stoch_v:>6.0f} {bb_v:>6.2f} {score:>8.2f} {signal:<12} {expected} [{status}]")

    if not all_passed:
        raise SystemExit("[FAIL] Fuzzy self-test failed")

    print("\n[PASS] fuzzy_module OK.")
