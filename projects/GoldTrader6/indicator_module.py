"""
indicator_module.py — Phase 1
Calculates all technical indicators:
  - Bollinger Bands (20, 2.0)
  - RSI (14)
  - Stochastic (%K=14, %D=3)
  - ATR-14 (short), ATR-50 (long)
  - Rolling StdDev (20)
  - Parkinson Volatility
  - Garman-Klass Volatility
  - Ensemble Volatility (5-component weighted average)
  - GARCH(1,1) forecast
"""

import numpy as np
import pandas as pd
import warnings
from typing import Optional

warnings.filterwarnings("ignore")


# ═══════════════════════════════════════════════════════
#  Ensemble Weights (from config — mirrors GoldTrader2)
# ═══════════════════════════════════════════════════════
ENSEMBLE_WEIGHTS = {
    "atr_short":    0.35,   # ATR-14: short-term reactive
    "atr_long":     0.20,   # ATR-50: long-term stable
    "rolling_std":  0.15,   # Rolling StdDev: close-based
    "parkinson":    0.15,   # Parkinson: High-Low range
    "garman_klass": 0.15,   # Garman-Klass: full OHLC
}

# ─── Bollinger Bands ──────────────────────────────────

def bollinger_bands(close: pd.Series,
                    period: int = 20,
                    std_dev: float = 2.0) -> pd.DataFrame:
    """
    Returns DataFrame with bb_upper, bb_middle, bb_lower, bb_width, bb_position.
    bb_position: 0.0 = at lower band, 1.0 = at upper band (clipped to [-0.5, 1.5])
    """
    middle = close.rolling(period).mean()
    std = close.rolling(period).std()
    upper = middle + std_dev * std
    lower = middle - std_dev * std
    width = (upper - lower) / middle
    # Normalised position: 0=lower, 1=upper
    band_range = upper - lower
    position = ((close - lower) / band_range).clip(-0.5, 1.5)

    return pd.DataFrame({
        "bb_upper":    upper,
        "bb_middle":   middle,
        "bb_lower":    lower,
        "bb_width":    width,
        "bb_position": position,
    }, index=close.index)


# ─── RSI ─────────────────────────────────────────────

def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI — returns Series [0, 100]."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi_val = 100 - (100 / (1 + rs))
    return rsi_val.rename("rsi")


# ─── Stochastic ───────────────────────────────────────

def stochastic(high: pd.Series,
               low: pd.Series,
               close: pd.Series,
               k_period: int = 14,
               d_period: int = 3) -> pd.DataFrame:
    """
    Stochastic Oscillator.
    stoch_k: raw %K
    stoch_d: smoothed %D (SMA of %K)
    """
    lowest_low   = low.rolling(k_period).min()
    highest_high = high.rolling(k_period).max()

    denom = (highest_high - lowest_low).replace(0, np.nan)
    k = 100 * (close - lowest_low) / denom
    d = k.rolling(d_period).mean()

    return pd.DataFrame({"stoch_k": k, "stoch_d": d}, index=close.index)


# ─── ATR ──────────────────────────────────────────────

def atr(high: pd.Series,
        low: pd.Series,
        close: pd.Series,
        period: int = 14) -> pd.Series:
    """Wilder's Average True Range."""
    prev_close = close.shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low  - prev_close).abs(),
    ], axis=1).max(axis=1)

    atr_val = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return atr_val.rename(f"atr_{period}")

def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.DataFrame:
    """Average Directional Index (ADX) with Wilder's smoothing."""
    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    up_move = high - high.shift()
    down_move = low.shift() - low
    
    pos_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
    neg_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)
    
    pos_dm = pd.Series(pos_dm, index=high.index)
    neg_dm = pd.Series(neg_dm, index=high.index)
    
    # Wilder's Smoothing (alpha=1/period)
    tr_smooth = tr.ewm(alpha=1/period, adjust=False).mean()
    pos_dm_smooth = pos_dm.ewm(alpha=1/period, adjust=False).mean()
    neg_dm_smooth = neg_dm.ewm(alpha=1/period, adjust=False).mean()
    
    plus_di = 100 * (pos_dm_smooth / tr_smooth)
    minus_di = 100 * (neg_dm_smooth / tr_smooth)
    
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).abs()
    adx_val = dx.ewm(alpha=1/period, adjust=False).mean()
    
    return pd.DataFrame({"adx": adx_val, "plus_di": plus_di, "minus_di": minus_di})

# ─── Rolling StdDev ───────────────────────────────────

def rolling_std(close: pd.Series, period: int = 20) -> pd.Series:
    """Rolling standard deviation of close price."""
    return close.rolling(period).std().rename("rolling_std")


# ─── Parkinson Volatility ─────────────────────────────

def parkinson_volatility(high: pd.Series,
                         low: pd.Series,
                         period: int = 20) -> pd.Series:
    """
    Parkinson (1980) estimator — uses High/Low range.
    Formula: sqrt( 1/(4*N*ln2) * sum(ln(H/L)^2) )
    More efficient than close-to-close for intraday data.
    """
    log_hl = np.log(high / low) ** 2
    factor = 1.0 / (4.0 * period * np.log(2))
    park = np.sqrt(factor * log_hl.rolling(period).sum())
    return park.rename("parkinson_vol")


# ─── Garman-Klass Volatility ──────────────────────────

def garman_klass_volatility(open_: pd.Series,
                            high: pd.Series,
                            low: pd.Series,
                            close: pd.Series,
                            period: int = 20) -> pd.Series:
    """
    Garman-Klass (1980) estimator — uses full OHLC.
    Formula per bar: 0.5*ln(H/L)^2 - (2*ln2-1)*ln(C/O)^2
    Most efficient OHLC volatility estimator.
    """
    log_hl = np.log(high / low) ** 2
    log_co = np.log(close / open_) ** 2
    gk_bar = 0.5 * log_hl - (2 * np.log(2) - 1) * log_co
    # Rolling mean and sqrt to get annualised-style estimate
    gk = np.sqrt(gk_bar.rolling(period).mean())
    return gk.rename("garman_klass_vol")


# ─── Ensemble Volatility ──────────────────────────────

def ensemble_volatility(df: pd.DataFrame,
                        weights: Optional[dict] = None) -> pd.Series:
    """
    Weighted ensemble of 5 volatility estimators.
    Requires columns: atr_14, atr_50, rolling_std, parkinson_vol, garman_klass_vol
    All estimators normalised by current close price for comparability.
    """
    if weights is None:
        weights = ENSEMBLE_WEIGHTS

    # Normalise by close to make price-independent
    close = df["close"]
    components = {
        "atr_short":    df["atr_14"] / close,
        "atr_long":     df["atr_50"] / close,
        "rolling_std":  df["rolling_std"] / close,
        "parkinson":    df["parkinson_vol"],
        "garman_klass": df["garman_klass_vol"],
    }

    total_weight = sum(weights.values())
    ensemble = sum(components[k] * (v / total_weight) for k, v in weights.items())
    # Convert back to price units
    ensemble = ensemble * close
    return ensemble.rename("ensemble_vol")


# ─── GARCH(1,1) ───────────────────────────────────────

def garch_forecast(returns: pd.Series,
                   window: int = 500,
                   horizon: int = 1) -> pd.Series:
    """
    Rolling GARCH(1,1) one-step-ahead variance forecast.
    Uses 'window' most recent observations for each fit.
    Returns conditional volatility (sigma, not sigma^2) × sqrt(252*12) for M5.

    Note: GARCH is CPU-intensive — computed every bar using last 'window' bars.
    For production, consider fitting every N bars and interpolating.
    """
    try:
        from arch import arch_model
    except ImportError:
        raise ImportError(
            "Package 'arch' not installed. Run: pip install arch"
        )

    n = len(returns)
    forecasts = np.full(n, np.nan)

    # Minimum observations for a reliable GARCH fit
    min_obs = max(window, 100)

    print(f"[indicator] Computing GARCH forecasts ({n - min_obs} iterations)...")

    for i in range(min_obs, n):
        r_window = returns.iloc[i - window: i] * 100  # scale for numerical stability
        try:
            model = arch_model(r_window, vol="Garch", p=1, q=1, rescale=False)
            res = model.fit(disp="off", show_warning=False)
            fc = res.forecast(horizon=horizon, reindex=False)
            # Extract variance, convert to vol, unscale
            var_fc = fc.variance.values[-1, 0]
            forecasts[i] = np.sqrt(max(var_fc, 1e-10)) / 100
        except Exception:
            # On rare convergence failure, carry forward last valid value
            if i > min_obs:
                forecasts[i] = forecasts[i - 1]

    return pd.Series(forecasts, index=returns.index, name="garch_forecast")


# ═══════════════════════════════════════════════════════
#  Main Orchestrator
# ═══════════════════════════════════════════════════════

def calculate_all(df: pd.DataFrame,
                  garch_window: int = 500,
                  compute_garch: bool = True) -> pd.DataFrame:
    """
    Run all indicators on a preprocessed OHLCV DataFrame.
    Returns the same DataFrame with new indicator columns appended.

    Parameters
    ----------
    df            : DataFrame from data_module.get_data()
    garch_window  : lookback window for rolling GARCH fit
    compute_garch : set False to skip GARCH (faster for quick tests)
    """
    result = df.copy()

    # Bollinger Bands
    bb = bollinger_bands(result["close"])
    result = pd.concat([result, bb], axis=1)
    
    # Bollinger Bandwidth & Expansion
    result["bb_width"] = (result["bb_upper"] - result["bb_lower"]) / result["bb_middle"]
    result["bb_width_roc"] = result["bb_width"] / result["bb_width"].shift(3) - 1.0


    # RSI
    result["rsi"] = rsi(result["close"])

    # Stochastic
    stoch = stochastic(result["high"], result["low"], result["close"])
    result = pd.concat([result, stoch], axis=1)

    # ATR variants
    result["atr_14"] = atr(result["high"], result["low"], result["close"], period=14)
    result["atr_50"] = atr(result["high"], result["low"], result["close"], period=50)

    # ADX Filter
    adx_df = adx(result["high"], result["low"], result["close"], period=14)
    result = pd.concat([result, adx_df], axis=1)

    # Rolling StdDev
    result["rolling_std"] = rolling_std(result["close"])

    # Macro Trend Filter (EMA 200)
    result["ema_50"] = result["close"].ewm(span=50, adjust=False).mean()
    result["ema_50_slope"] = result["ema_50"] - result["ema_50"].shift(5)
    result["ema_200"] = result["close"].ewm(span=200, adjust=False).mean()

    # Volume Spike Filter (Breakout confirmation)
    if "tick_volume" in result.columns:
        result["vol_sma"] = result["tick_volume"].rolling(window=20, min_periods=1).mean()
        result["vol_spike"] = result["tick_volume"] / result["vol_sma"]
    elif "volume" in result.columns:
        result["vol_sma"] = result["volume"].rolling(window=20, min_periods=1).mean()
        result["vol_spike"] = result["volume"] / result["vol_sma"]
    else:
        result["vol_spike"] = 1.0


    # Parkinson & Garman-Klass
    result["parkinson_vol"] = parkinson_volatility(result["high"], result["low"])
    result["garman_klass_vol"] = garman_klass_volatility(
        result["open"], result["high"], result["low"], result["close"]
    )

    # Ensemble Volatility
    result["ensemble_vol"] = ensemble_volatility(result)

    # GARCH
    if compute_garch:
        try:
            result["garch_forecast"] = garch_forecast(result["returns"], window=garch_window)
        except ImportError as exc:
            result["garch_forecast"] = np.nan
            print(f"[indicator] GARCH skipped: {exc}")
    else:
        result["garch_forecast"] = np.nan
        print("[indicator] GARCH skipped (compute_garch=False).")

    print(f"[indicator] All indicators calculated. Final shape: {result.shape}")
    return result


# ─── Self-test ────────────────────────────────────────

if __name__ == "__main__":
    from data_module import get_data

    CSV_PATH = "xauusd_m5.csv"

    print("=" * 60)
    print("  indicator_module.py — Self Test")
    print("=" * 60)

    # Load data
    df = get_data(path=CSV_PATH, mode="csv")

    # Run indicators (skip GARCH for fast test — set True for full run)
    COMPUTE_GARCH = False   # ← set True to enable GARCH (takes ~1-2 min)

    result = calculate_all(df, compute_garch=COMPUTE_GARCH)

    # ── Spot check last 5 rows ──
    indicator_cols = [
        "close", "bb_upper", "bb_lower", "bb_position",
        "rsi", "stoch_k", "stoch_d",
        "atr_14", "atr_50",
        "rolling_std", "parkinson_vol", "garman_klass_vol",
        "ensemble_vol", "garch_forecast",
    ]
    print(f"\n=== Last 5 rows — Indicator Snapshot ===")
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 200)
    pd.set_option("display.float_format", "{:.4f}".format)
    print(result[indicator_cols].tail(5).to_string())

    # ── NaN counts ──
    nan_counts = result[indicator_cols].isnull().sum()
    print(f"\n=== NaN counts ===\n{nan_counts}")

    # ── Sanity checks ──
    last = result.iloc[-1]
    print("\n=== Sanity Checks (last bar) ===")
    print(f"  RSI          : {last['rsi']:.2f}  (expected 0-100)")
    print(f"  Stoch %K     : {last['stoch_k']:.2f}  (expected 0-100)")
    print(f"  BB Position  : {last['bb_position']:.3f}  (0=lower, 1=upper)")
    print(f"  ATR-14       : {last['atr_14']:.3f}")
    print(f"  ATR-50       : {last['atr_50']:.3f}")
    print(f"  Parkinson    : {last['parkinson_vol']:.6f}")
    print(f"  Garman-Klass : {last['garman_klass_vol']:.6f}")
    print(f"  Ensemble Vol : {last['ensemble_vol']:.4f}")
    print(f"  GARCH        : {last['garch_forecast']}")

    assert 0 <= last["rsi"] <= 100, "RSI out of range!"
    assert 0 <= last["stoch_k"] <= 100, "Stoch %K out of range!"
    assert last["atr_14"] > 0, "ATR-14 must be positive!"
    assert last["ensemble_vol"] > 0, "Ensemble vol must be positive!"

    print("\n[PASS] indicator_module OK — ready for Phase 2 (fuzzy_module.py).")
