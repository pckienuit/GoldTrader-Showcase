"""
QuantMathEngine — All technical indicators for GoldTrader5.

Fuzzy inputs  : ensemble_vol, semi_dev, obv_flow, adx, volume_anomaly
Cluster inputs: rsi, ema_cross, price_vs_ema50, candle_structure
Shared util   : atr, tick_quality_score

ZERO MT5 dependency. Accepts numpy arrays or pandas Series.
All functions are pure (no side effects, no global state).
"""

from __future__ import annotations

import math
import numpy as np
import pandas as pd
from typing import Union

ArrayLike = Union[np.ndarray, pd.Series]


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _to_array(x: ArrayLike) -> np.ndarray:
    """Convert Series or ndarray to float64 ndarray."""
    if isinstance(x, pd.Series):
        return x.to_numpy(dtype=np.float64, na_value=np.nan)
    return np.asarray(x, dtype=np.float64)


def _sma(arr: np.ndarray, period: int) -> np.ndarray:
    """Simple moving average. First (period-1) values are nan."""
    out = np.full(len(arr), np.nan)
    cumsum = np.cumsum(np.where(np.isnan(arr), 0, arr))
    out[period - 1:] = (cumsum[period - 1:] - np.concatenate([[0], cumsum[:-(period)]])) / period
    return out


def _ema(arr: np.ndarray, period: int) -> np.ndarray:
    """Exponential moving average. Uses pandas for correctness."""
    s = pd.Series(arr)
    return s.ewm(span=period, adjust=False).mean().to_numpy(dtype=np.float64)


def _true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    """True Range array."""
    prev_close = np.concatenate([[np.nan], close[:-1]])
    tr = np.maximum(
        high - low,
        np.maximum(
            np.abs(high - prev_close),
            np.abs(low - prev_close),
        ),
    )
    return tr


# ─────────────────────────────────────────────────────────────────────────────
# Tick Quality
# ─────────────────────────────────────────────────────────────────────────────

def tick_quality_score(current_spread: float, median_spread: float) -> float:
    """
    Discount factor for tick-volume-based signals when spread is wide.

    Returns:
        1.0  — spread normal, tick data reliable
        0.0  — spread ≥ 2x median, tick data unreliable
        [0,1] — linear interpolation between the two

    Formula: max(0, min(1, 2.0 - current/median))
    When current == median → score = 1.0 (fully trusted)
    When current == 2x median → score = 0.0 (fully discounted)
    """
    if median_spread <= 0:
        return 0.5  # unknown baseline → half trust
    ratio = current_spread / median_spread
    return float(max(0.0, min(1.0, 2.0 - ratio)))


# ─────────────────────────────────────────────────────────────────────────────
# Volatility (FuzzyBrain input 1: Volatility_Regime [0,5])
# ─────────────────────────────────────────────────────────────────────────────

def garman_klass_vol(high: ArrayLike, low: ArrayLike, close: ArrayLike,
                     open_: ArrayLike, window: int = 20) -> np.ndarray:
    """
    Garman-Klass volatility estimator (rolling).
    More efficient than close-to-close for OHLC data.
    Returns annualised daily vol (scaled by sqrt(252)).
    """
    h = _to_array(high)
    l = _to_array(low)
    c = _to_array(close)
    o = _to_array(open_)

    log_hl = np.log(h / l) ** 2
    log_co = np.log(c / o) ** 2

    gk = 0.5 * log_hl - (2 * math.log(2) - 1) * log_co

    # Rolling mean
    gk_roll = pd.Series(gk).rolling(window, min_periods=window // 2).mean().to_numpy()
    return np.sqrt(np.maximum(gk_roll, 0) * 252)


def parkinson_vol(high: ArrayLike, low: ArrayLike, window: int = 20) -> np.ndarray:
    """
    Parkinson volatility estimator (rolling).
    Uses only High/Low — good when Open/Close differ in quality.
    Returns annualised vol.
    """
    h = _to_array(high)
    l = _to_array(low)

    log_hl2 = np.log(h / l) ** 2
    factor = 1.0 / (4.0 * math.log(2))

    pk = pd.Series(log_hl2).rolling(window, min_periods=window // 2).mean().to_numpy()
    return np.sqrt(np.maximum(pk * factor, 0) * 252)


def ensemble_vol(high: ArrayLike, low: ArrayLike, close: ArrayLike,
                 open_: ArrayLike, window: int = 20) -> np.ndarray:
    """
    Ensemble volatility: equal-weight average of GK and Parkinson.
    Range mapped to [0, 5] for FuzzyBrain input.

    Mapping: raw annualised vol 0 → 0, ≥ 0.50 → 5.0 (50% ann vol = extreme)
    """
    gk = garman_klass_vol(high, low, close, open_, window)
    pk = parkinson_vol(high, low, window)
    raw = (gk + pk) / 2.0
    # Clamp and scale to [0, 5]: 0.10 ann vol → 1, 0.50 → 5
    scaled = np.clip(raw / 0.10, 0.0, 5.0)
    return scaled


# ─────────────────────────────────────────────────────────────────────────────
# Semi-deviation (FuzzyBrain input 2: Tail_Risk [0,5])
# ─────────────────────────────────────────────────────────────────────────────

def semi_dev(close: ArrayLike, window: int = 30) -> np.ndarray:
    """
    Rolling semi-deviation (downside risk measure).
    Only negative returns contribute.
    Range mapped to [0, 5].

    A higher value means more downside tail risk.
    """
    c = _to_array(close)
    ret = np.diff(np.log(c))
    ret = np.concatenate([[np.nan], ret])

    result = np.full(len(c), np.nan)
    for i in range(window, len(c)):
        window_ret = ret[i - window + 1: i + 1]
        neg = window_ret[window_ret < 0]
        if len(neg) == 0:
            result[i] = 0.0
        else:
            result[i] = float(np.sqrt(np.mean(neg ** 2)))

    # Scale to [0, 5]: 0.004 daily semi-dev → 4, 0.005 → 5
    scaled = np.clip(result / 0.001, 0.0, 5.0)
    return scaled


# ─────────────────────────────────────────────────────────────────────────────
# OBV Flow (FuzzyBrain input 3: Tick_Activity_Flow [-1, 1])
# ─────────────────────────────────────────────────────────────────────────────

def obv_flow(close: ArrayLike, tick_volume: ArrayLike,
             tick_qual: float = 1.0, window: int = 20) -> np.ndarray:
    """
    On-Balance Volume flow, normalised to [-1, 1].
    Discounted by tick_quality_score to suppress noise during wide-spread periods.

    Steps:
      1. Compute raw OBV (cumulative signed tick_volume)
      2. Normalise: (OBV - SMA(OBV, window)) / std(OBV, window) → z-score
      3. Clamp to [-3, 3] then remap to [-1, 1]
      4. Multiply by tick_qual → 0 when spread huge

    Returns array the same length as close.
    """
    c = _to_array(close)
    tv = _to_array(tick_volume)

    # Step 1: raw OBV
    direction = np.sign(np.diff(c))
    direction = np.concatenate([[0.0], direction])
    raw_obv = np.cumsum(direction * tv)

    # Step 2: rolling normalise
    s = pd.Series(raw_obv)
    mean = s.rolling(window, min_periods=window // 2).mean().to_numpy()
    std = s.rolling(window, min_periods=window // 2).std(ddof=0).to_numpy()

    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(std > 0, (raw_obv - mean) / std, 0.0)

    # Step 3: clamp to [-3,3] then scale to [-1,1]
    normalised = np.clip(z / 3.0, -1.0, 1.0)

    # Step 4: tick quality discount
    return normalised * float(tick_qual)


# ─────────────────────────────────────────────────────────────────────────────
# ADX (FuzzyBrain input 4: ADX_Strength [0, 60])
# ─────────────────────────────────────────────────────────────────────────────

def adx(high: ArrayLike, low: ArrayLike, close: ArrayLike,
        period: int = 14) -> np.ndarray:
    """
    Average Directional Index.
    Returns ADX values in [0, 60] range (clamped).
    Values > 25 = trending, > 40 = strong trend.
    """
    h = _to_array(high)
    l = _to_array(low)
    c = _to_array(close)

    n = len(h)
    dm_plus = np.zeros(n)
    dm_minus = np.zeros(n)

    for i in range(1, n):
        up = h[i] - h[i - 1]
        dn = l[i - 1] - l[i]
        dm_plus[i] = up if (up > dn and up > 0) else 0.0
        dm_minus[i] = dn if (dn > up and dn > 0) else 0.0

    tr = _true_range(h, l, c)

    # Wilder smoothing
    def wilder_smooth(arr: np.ndarray, p: int) -> np.ndarray:
        out = np.full(n, np.nan)
        # Seed with simple sum
        valid = ~np.isnan(arr)
        first = np.where(valid)[0]
        if len(first) < p:
            return out
        start = first[0] + p - 1
        if start >= n:
            return out
        out[start] = np.sum(arr[first[0]: first[0] + p])
        for i in range(start + 1, n):
            out[i] = out[i - 1] - out[i - 1] / p + arr[i]
        return out

    atr_w = wilder_smooth(tr, period)
    dmp_w = wilder_smooth(dm_plus, period)
    dmm_w = wilder_smooth(dm_minus, period)

    with np.errstate(divide="ignore", invalid="ignore"):
        di_plus = np.where(atr_w > 0, 100 * dmp_w / atr_w, 0.0)
        di_minus = np.where(atr_w > 0, 100 * dmm_w / atr_w, 0.0)
        di_sum = di_plus + di_minus
        dx = np.where(di_sum > 0, 100 * np.abs(di_plus - di_minus) / di_sum, 0.0)

    adx_arr = wilder_smooth(dx, period)
    return np.clip(np.where(np.isnan(adx_arr), 0.0, adx_arr), 0.0, 60.0)


# ─────────────────────────────────────────────────────────────────────────────
# Volume Anomaly (FuzzyBrain input 5: Tick_Activity_Spike [0, 3])
# ─────────────────────────────────────────────────────────────────────────────

def volume_anomaly(tick_volume: ArrayLike, tick_qual: float = 1.0,
                   sma_period: int = 20) -> np.ndarray:
    """
    Tick volume spike ratio: current_tick_vol / SMA(tick_vol, 20).
    Discounted by tick_quality_score.
    Clamped to [0, 3].

    1.0 = average activity, 2.0 = double the norm, 3.0 = extreme spike.
    """
    tv = _to_array(tick_volume)
    sma = _sma(tv, sma_period)

    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(sma > 0, tv / sma, 1.0)

    clamped = np.clip(ratio, 0.0, 3.0)
    # Discount: when tick_qual=0, spike → neutral (1.0)
    discounted = clamped * float(tick_qual) + 1.0 * (1.0 - float(tick_qual))
    return np.clip(discounted, 0.0, 3.0)


# ─────────────────────────────────────────────────────────────────────────────
# ATR (shared utility for SL/TP/trailing)
# ─────────────────────────────────────────────────────────────────────────────

def atr(high: ArrayLike, low: ArrayLike, close: ArrayLike,
        period: int = 14) -> np.ndarray:
    """
    Average True Range (Wilder smoothing).
    Returns raw price-unit ATR array (same length as input).
    """
    h = _to_array(high)
    l = _to_array(low)
    c = _to_array(close)

    tr = _true_range(h, l, c)

    out = np.full(len(tr), np.nan)
    # Seed: simple average of first 'period' TRs
    valid = np.where(~np.isnan(tr))[0]
    if len(valid) < period:
        return out

    start = valid[0] + period - 1
    if start >= len(tr):
        return out

    out[start] = np.nanmean(tr[valid[0]: valid[0] + period])
    for i in range(start + 1, len(tr)):
        if not np.isnan(tr[i]):
            out[i] = (out[i - 1] * (period - 1) + tr[i]) / period

    return out


# ─────────────────────────────────────────────────────────────────────────────
# RSI (ClusterEngine input 1)
# ─────────────────────────────────────────────────────────────────────────────

def rsi(close: ArrayLike, period: int = 14) -> np.ndarray:
    """
    RSI using Wilder smoothing.
    Returns values in [0, 100].
    """
    c = _to_array(close)
    delta = np.diff(c)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)

    n = len(c)
    out = np.full(n, np.nan)

    if n < period + 1:
        return out

    avg_gain = np.mean(gain[:period])
    avg_loss = np.mean(loss[:period])

    out[period] = 100.0 - (100.0 / (1.0 + avg_gain / avg_loss)) \
        if avg_loss > 0 else 100.0

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gain[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + loss[i - 1]) / period
        if avg_loss > 0:
            out[i] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
        else:
            out[i] = 100.0

    return out


# ─────────────────────────────────────────────────────────────────────────────
# EMA Cross (ClusterEngine input 2)
# ─────────────────────────────────────────────────────────────────────────────

def ema_cross(close: ArrayLike, fast: int = 9, slow: int = 21,
              threshold_pct: float = 0.02) -> np.ndarray:
    """
    EMA crossover signal.
    Returns array of: +1 (bullish), -1 (bearish), 0 (neutral/near).

    threshold_pct: percentage of price within which EMAs are considered 'near'
    (avoids false signals on tiny differences).
    """
    c = _to_array(close)
    fast_ema = _ema(c, fast)
    slow_ema = _ema(c, slow)

    diff = fast_ema - slow_ema
    threshold = c * (threshold_pct / 100.0)

    out = np.where(diff > threshold, 1.0,
           np.where(diff < -threshold, -1.0, 0.0))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Price vs EMA50 (ClusterEngine input 3)
# ─────────────────────────────────────────────────────────────────────────────

def price_vs_ema50(close: ArrayLike, period: int = 50,
                   threshold_pct: float = 0.05) -> np.ndarray:
    """
    Close vs EMA50 signal.
    Returns: +1 (close well above), -1 (close well below), 0 (near EMA).

    threshold_pct: minimum % separation to count as above/below.
    """
    c = _to_array(close)
    ema50 = _ema(c, period)

    diff_pct = (c - ema50) / ema50 * 100.0

    out = np.where(diff_pct > threshold_pct, 1.0,
           np.where(diff_pct < -threshold_pct, -1.0, 0.0))
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Candle Structure (ClusterEngine input 4)
# ─────────────────────────────────────────────────────────────────────────────

def candle_structure(close: ArrayLike, open_: ArrayLike,
                     consecutive: int = 3) -> np.ndarray:
    """
    Detect streaks of bullish/bearish consecutive candles.
    Returns: +1 (≥ consecutive bull candles), -1 (≥ consecutive bear candles), 0.

    Bullish candle: close > open
    Bearish candle: close < open
    """
    c = _to_array(close)
    o = _to_array(open_)

    direction = np.where(c > o, 1.0, np.where(c < o, -1.0, 0.0))
    n = len(direction)
    out = np.zeros(n)

    for i in range(consecutive - 1, n):
        window = direction[i - consecutive + 1: i + 1]
        if np.all(window == 1.0):
            out[i] = 1.0
        elif np.all(window == -1.0):
            out[i] = -1.0
        # else: out[i] = 0.0 (mixed)

    return out


# ─────────────────────────────────────────────────────────────────────────────
# Convenience: compute all FuzzyBrain inputs at once
# ─────────────────────────────────────────────────────────────────────────────

def compute_fuzzy_inputs(
    df_m30: pd.DataFrame,
    df_h1: pd.DataFrame,
    current_spread: float,
    median_spread: float,
) -> dict[str, float]:
    """
    Compute all 5 FuzzyBrain inputs from multi-TF DataFrames.
    Returns the LATEST scalar value for each input.

    Args:
        df_m30: M30 OHLCV DataFrame (columns: open, high, low, close, tick_volume)
        df_h1:  H1 OHLCV DataFrame
        current_spread: current bid-ask spread in points
        median_spread: rolling median spread (from SpreadTracker)

    Returns:
        {
            "Volatility_Regime": float [0,5],
            "Tail_Risk": float [0,5],
            "Tick_Activity_Flow": float [-1,1],
            "ADX_Strength": float [0,60],
            "Tick_Activity_Spike": float [0,3],
        }
    """
    tq = tick_quality_score(current_spread, median_spread)

    vol_arr = ensemble_vol(
        df_h1["high"], df_h1["low"], df_h1["close"], df_h1["open"]
    )
    tail_arr = semi_dev(df_m30["close"])
    flow_arr = obv_flow(
        df_m30["close"], df_m30["tick_volume"], tick_qual=tq
    )
    adx_arr = adx(df_m30["high"], df_m30["low"], df_m30["close"])
    spike_arr = volume_anomaly(df_m30["tick_volume"], tick_qual=tq)

    def last_valid(arr: np.ndarray) -> float:
        valid = arr[~np.isnan(arr)]
        return float(valid[-1]) if len(valid) > 0 else 0.0

    return {
        "Volatility_Regime": last_valid(vol_arr),
        "Tail_Risk":          last_valid(tail_arr),
        "Tick_Activity_Flow": last_valid(flow_arr),
        "ADX_Strength":       last_valid(adx_arr),
        "Tick_Activity_Spike": last_valid(spike_arr),
    }


def compute_cluster_inputs(df_m30: pd.DataFrame) -> dict[str, float]:
    """
    Compute all 4 ClusterEngine inputs from M30 DataFrame.
    Returns the LATEST scalar value for each dimension.

    Returns:
        {
            "RSI": float [0,100],
            "EMA_Cross": float {-1, 0, +1},
            "Price_vs_EMA50": float {-1, 0, +1},
            "Candle_Structure": float {-1, 0, +1},
        }
    """
    rsi_arr    = rsi(df_m30["close"])
    cross_arr  = ema_cross(df_m30["close"])
    pema_arr   = price_vs_ema50(df_m30["close"])
    cstr_arr   = candle_structure(df_m30["close"], df_m30["open"])

    def last_valid(arr: np.ndarray) -> float:
        valid = arr[~np.isnan(arr)]
        return float(valid[-1]) if len(valid) > 0 else 0.0

    return {
        "RSI":             last_valid(rsi_arr),
        "EMA_Cross":       last_valid(cross_arr),
        "Price_vs_EMA50":  last_valid(pema_arr),
        "Candle_Structure": last_valid(cstr_arr),
    }
