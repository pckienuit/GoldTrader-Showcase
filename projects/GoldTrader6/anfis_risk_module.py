"""
ANFIS-inspired risk management for the fuzzy trading system.

This module follows fuzzy-trading-system.md:
- GARCH percentile regimes: calm, normal, shock, black_swan
- Shock shifts 75% of volatility weight to ATR-14
- Dynamic SL is clamped to 40..500 pips
- Risk is 0.5%, 0.4%, 0.3% for calm, normal, shock
"""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np
import pandas as pd

from config import (
    LOT_MAX,
    LOT_MIN,
    PIP_SIZE,
    PIP_VALUE_PER_LOT,
    RISK_CALM_PCT,
    RISK_NORMAL_PCT,
    RISK_SHOCK_PCT,
    SL_MAX_PIPS,
    SL_MIN_PIPS,
)


BASE_WEIGHTS = {
    "atr_short": 0.35,
    "atr_long": 0.20,
    "rolling_std": 0.15,
    "parkinson": 0.15,
    "garman_klass": 0.15,
}

REGIME_PERCENTILES = {
    "calm": 30,
    "shock": 70,
    "black_swan": 95,
}

SL_MULTIPLIERS = {
    "calm": 1.0,
    "normal": 1.2,
    "shock": 1.5,
    "black_swan": 2.0,
}

RISK_PERCENT = {
    "calm": RISK_CALM_PCT,
    "normal": RISK_NORMAL_PCT,
    "shock": RISK_SHOCK_PCT,
    "black_swan": 0.0,
}


def detect_regime(garch_value: float, historical_garch: pd.Series) -> str:
    """Classify the current volatility regime from GARCH percentiles."""
    clean_history = historical_garch.dropna() if historical_garch is not None else pd.Series(dtype=float)
    if pd.isna(garch_value) or clean_history.empty:
        return "normal"

    p30 = np.percentile(clean_history, REGIME_PERCENTILES["calm"])
    p70 = np.percentile(clean_history, REGIME_PERCENTILES["shock"])
    p95 = np.percentile(clean_history, REGIME_PERCENTILES["black_swan"])

    if garch_value >= p95:
        return "black_swan"
    if garch_value >= p70:
        return "shock"
    if garch_value < p30:
        return "calm"
    return "normal"


def adapt_ensemble_weights(
    garch_value_or_regime: float | str,
    historical_garch: pd.Series | None = None,
) -> Dict[str, float]:
    """
    Return regime-adapted volatility ensemble weights.

    Accepts either a regime string or the spec signature
    adapt_ensemble_weights(garch_value, historical_garch).
    """
    if isinstance(garch_value_or_regime, str):
        regime = garch_value_or_regime
    else:
        history = historical_garch if historical_garch is not None else pd.Series(dtype=float)
        regime = detect_regime(garch_value_or_regime, history)

    weights = BASE_WEIGHTS.copy()

    if regime == "calm":
        weights = {
            "atr_short": 0.15,
            "atr_long": 0.40,
            "rolling_std": 0.25,
            "parkinson": 0.10,
            "garman_klass": 0.10,
        }
    elif regime in {"shock", "black_swan"}:
        weights = {
            "atr_short": 0.75,
            "atr_long": 0.05,
            "rolling_std": 0.05,
            "parkinson": 0.075,
            "garman_klass": 0.075,
        }

    total = sum(weights.values())
    return {name: value / total for name, value in weights.items()}


def calculate_dynamic_sl(ensemble_vol: float, regime: str) -> float:
    """Calculate stop loss in pips from price-unit volatility."""
    if pd.isna(ensemble_vol) or ensemble_vol <= 0:
        return SL_MIN_PIPS

    vol_pips = ensemble_vol / PIP_SIZE
    raw_sl = vol_pips * SL_MULTIPLIERS.get(regime, SL_MULTIPLIERS["normal"])
    return float(np.clip(raw_sl, SL_MIN_PIPS, SL_MAX_PIPS))


def calculate_lot_size(balance: float, sl_pips: float, regime: str) -> float:
    """Calculate lot size from account balance, SL distance, and regime risk."""
    if regime == "black_swan":
        return 0.0

    risk_pct = RISK_PERCENT.get(regime, RISK_NORMAL_PCT)
    risk_amount = balance * (risk_pct / 100.0)

    if sl_pips <= 0 or PIP_VALUE_PER_LOT <= 0:
        return LOT_MIN

    raw_lot = risk_amount / (sl_pips * PIP_VALUE_PER_LOT)
    rounded_lot = np.floor(raw_lot * 100.0) / 100.0
    return float(np.clip(rounded_lot, LOT_MIN, LOT_MAX))


def assess_risk(
    balance: float,
    garch_value: float,
    historical_garch: pd.Series,
    current_vols: Dict[str, float],
) -> Tuple[str, float, float, Dict[str, float]]:
    """Run regime detection, weight adaptation, SL, and lot sizing."""
    regime = detect_regime(garch_value, historical_garch)
    weights = adapt_ensemble_weights(regime)
    adapted_vol = sum(float(current_vols[name]) * weights[name] for name in BASE_WEIGHTS)
    sl_pips = calculate_dynamic_sl(adapted_vol, regime)
    lot = calculate_lot_size(balance, sl_pips, regime)
    return regime, sl_pips, lot, weights


if __name__ == "__main__":
    print("=" * 60)
    print("  anfis_risk_module.py -- Self Test")
    print("=" * 60)

    rng = np.random.default_rng(42)
    mock_history = pd.Series(rng.lognormal(mean=-5, sigma=0.5, size=1000))
    p30 = np.percentile(mock_history, 30)
    p70 = np.percentile(mock_history, 70)
    p95 = np.percentile(mock_history, 95)

    mock_vols = {
        "atr_short": 7.0,
        "atr_long": 6.0,
        "rolling_std": 6.2,
        "parkinson": 6.5,
        "garman_klass": 6.4,
    }

    scenarios = [
        ("calm", p30 * 0.8),
        ("normal", (p30 + p70) / 2),
        ("shock", p70 * 1.1),
        ("black_swan", p95 * 1.2),
    ]

    for expected, garch_value in scenarios:
        regime, sl_pips, lot, weights = assess_risk(10_000.0, garch_value, mock_history, mock_vols)
        print(f"{expected:<11} -> regime={regime:<10} sl={sl_pips:>6.1f}p lot={lot:>4.2f} atr14_w={weights['atr_short']:.2f}")
        assert regime == expected
        assert SL_MIN_PIPS <= sl_pips <= SL_MAX_PIPS
        if regime == "black_swan":
            assert lot == 0.0
        else:
            assert LOT_MIN <= lot <= LOT_MAX

    print("\n[PASS] anfis_risk_module OK.")
