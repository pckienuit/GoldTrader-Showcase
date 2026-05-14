"""
Tests for quant_math.py — all indicators and tick quality.
Uses synthetic OHLCV data (no MT5 required).
"""

import math
import numpy as np
import pandas as pd
import pytest

from quant_math import (
    tick_quality_score,
    garman_klass_vol,
    parkinson_vol,
    ensemble_vol,
    semi_dev,
    obv_flow,
    adx,
    volume_anomaly,
    atr,
    rsi,
    ema_cross,
    price_vs_ema50,
    candle_structure,
    compute_fuzzy_inputs,
    compute_cluster_inputs,
)


# ─── Fixtures ────────────────────────────────────────────────────────────────

def make_trending_up(n: int = 100, start: float = 2000.0, step: float = 1.0) -> pd.DataFrame:
    """Steady uptrend: each close > previous close."""
    close  = np.array([start + i * step for i in range(n)])
    open_  = close - step * 0.5
    high   = close + step * 0.3
    low    = open_ - step * 0.2
    tick_v = np.full(n, 100.0)
    return pd.DataFrame({"open": open_, "high": high, "low": low,
                          "close": close, "tick_volume": tick_v})


def make_trending_down(n: int = 100, start: float = 2100.0, step: float = 1.0) -> pd.DataFrame:
    """Steady downtrend."""
    close  = np.array([start - i * step for i in range(n)])
    open_  = close + step * 0.5
    high   = open_ + step * 0.2
    low    = close - step * 0.3
    tick_v = np.full(n, 100.0)
    return pd.DataFrame({"open": open_, "high": high, "low": low,
                          "close": close, "tick_volume": tick_v})


def make_ranging(n: int = 100, center: float = 2000.0,
                 amplitude: float = 10.0) -> pd.DataFrame:
    """Sine-wave ranging market."""
    t = np.linspace(0, 4 * np.pi, n)
    close = center + amplitude * np.sin(t)
    open_ = center + amplitude * np.sin(t - 0.1)
    high  = np.maximum(open_, close) + 2.0
    low   = np.minimum(open_, close) - 2.0
    tick_v = np.full(n, 80.0)
    return pd.DataFrame({"open": open_, "high": high, "low": low,
                          "close": close, "tick_volume": tick_v})


def make_volatile(n: int = 100, seed: int = 42) -> pd.DataFrame:
    """High-volatility random market."""
    rng = np.random.default_rng(seed)
    ret = rng.normal(0, 0.015, n)
    close = 2000.0 * np.cumprod(1 + ret)
    open_ = close * (1 + rng.normal(0, 0.003, n))
    high  = np.maximum(close, open_) * (1 + np.abs(rng.normal(0, 0.005, n)))
    low   = np.minimum(close, open_) * (1 - np.abs(rng.normal(0, 0.005, n)))
    tick_v = np.abs(rng.normal(100, 30, n))
    return pd.DataFrame({"open": open_, "high": high, "low": low,
                          "close": close, "tick_volume": tick_v})


# ─── tick_quality_score ──────────────────────────────────────────────────────

class TestTickQualityScore:
    def test_normal_spread_returns_1(self):
        assert tick_quality_score(10.0, 10.0) == pytest.approx(1.0)

    def test_double_spread_returns_0(self):
        assert tick_quality_score(20.0, 10.0) == pytest.approx(0.0)

    def test_half_spread_clamped_to_1(self):
        # ratio=0.5 → 2-0.5=1.5 → clamped to 1.0
        assert tick_quality_score(5.0, 10.0) == pytest.approx(1.0)

    def test_zero_median_returns_half(self):
        assert tick_quality_score(10.0, 0.0) == pytest.approx(0.5)

    def test_1_5x_spread_returns_0_5(self):
        assert tick_quality_score(15.0, 10.0) == pytest.approx(0.5)

    def test_always_between_0_and_1(self):
        for cs, ms in [(0.1, 10), (10, 10), (25, 10), (100, 10)]:
            score = tick_quality_score(cs, ms)
            assert 0.0 <= score <= 1.0


# ─── Volatility Estimators ───────────────────────────────────────────────────

class TestGarmanKlassVol:
    def test_returns_array_same_length(self):
        df = make_volatile()
        result = garman_klass_vol(df.high, df.low, df.close, df.open)
        assert len(result) == len(df)

    def test_volatile_market_higher_than_ranging(self):
        vol_df = make_volatile()
        rng_df = make_ranging()
        gk_v = garman_klass_vol(vol_df.high, vol_df.low, vol_df.close, vol_df.open)
        gk_r = garman_klass_vol(rng_df.high, rng_df.low, rng_df.close, rng_df.open)
        v_last = gk_v[~np.isnan(gk_v)][-1]
        r_last = gk_r[~np.isnan(gk_r)][-1]
        assert v_last > r_last

    def test_no_negative_values(self):
        df = make_volatile()
        result = garman_klass_vol(df.high, df.low, df.close, df.open)
        assert np.all(result[~np.isnan(result)] >= 0)


class TestParkinsonVol:
    def test_returns_array_same_length(self):
        df = make_volatile()
        result = parkinson_vol(df.high, df.low)
        assert len(result) == len(df)

    def test_no_negative_values(self):
        df = make_volatile()
        result = parkinson_vol(df.high, df.low)
        assert np.all(result[~np.isnan(result)] >= 0)


class TestEnsembleVol:
    def test_range_0_to_5(self):
        for df in [make_volatile(), make_ranging(), make_trending_up()]:
            result = ensemble_vol(df.high, df.low, df.close, df.open)
            valid = result[~np.isnan(result)]
            assert np.all(valid >= 0), "ensemble_vol below 0"
            assert np.all(valid <= 5.0), f"ensemble_vol above 5: max={valid.max():.4f}"

    def test_volatile_higher_than_ranging(self):
        vol = make_volatile()
        rng = make_ranging()
        ev_v = ensemble_vol(vol.high, vol.low, vol.close, vol.open)
        ev_r = ensemble_vol(rng.high, rng.low, rng.close, rng.open)
        v_last = ev_v[~np.isnan(ev_v)][-1]
        r_last = ev_r[~np.isnan(ev_r)][-1]
        assert v_last > r_last


# ─── Semi-deviation ───────────────────────────────────────────────────────────

class TestSemiDev:
    def test_range_0_to_5(self):
        for df in [make_volatile(), make_trending_up(), make_ranging()]:
            result = semi_dev(df.close)
            valid = result[~np.isnan(result)]
            assert np.all(valid >= 0)
            assert np.all(valid <= 5.0)

    def test_returns_same_length(self):
        df = make_volatile()
        result = semi_dev(df.close)
        assert len(result) == len(df)

    def test_trending_up_has_lower_semi_dev(self):
        """Steady uptrend = no negative returns → semi_dev near 0."""
        up = make_trending_up()
        sd = semi_dev(up.close)
        valid = sd[~np.isnan(sd)]
        assert valid[-1] < 1.0  # should be near 0


# ─── OBV Flow ────────────────────────────────────────────────────────────────

class TestOBVFlow:
    def test_range_minus1_to_1(self):
        df = make_trending_up()
        result = obv_flow(df.close, df.tick_volume)
        valid = result[~np.isnan(result)]
        assert np.all(valid >= -1.0)
        assert np.all(valid <= 1.0)

    def test_returns_same_length(self):
        df = make_trending_up()
        result = obv_flow(df.close, df.tick_volume)
        assert len(result) == len(df)

    def test_uptrend_positive_flow(self):
        df = make_trending_up(n=100)
        result = obv_flow(df.close, df.tick_volume)
        valid = result[~np.isnan(result)]
        # In a strong uptrend, OBV flow should be positive
        assert valid[-1] > 0

    def test_downtrend_negative_flow(self):
        df = make_trending_down(n=100)
        result = obv_flow(df.close, df.tick_volume)
        valid = result[~np.isnan(result)]
        assert valid[-1] < 0

    def test_zero_tick_quality_returns_zero_flow(self):
        df = make_trending_up()
        result = obv_flow(df.close, df.tick_volume, tick_qual=0.0)
        # All values should be 0 (fully discounted)
        assert np.all(result == 0.0)

    def test_partial_tick_quality_reduces_magnitude(self):
        df = make_trending_up()
        full = obv_flow(df.close, df.tick_volume, tick_qual=1.0)
        half = obv_flow(df.close, df.tick_volume, tick_qual=0.5)
        assert np.all(np.abs(half) <= np.abs(full) + 1e-9)


# ─── ADX ─────────────────────────────────────────────────────────────────────

class TestADX:
    def test_range_0_to_60(self):
        for df in [make_volatile(), make_trending_up(), make_ranging()]:
            result = adx(df.high, df.low, df.close)
            valid = result[~np.isnan(result)]
            assert np.all(valid >= 0)
            assert np.all(valid <= 60.0)

    def test_returns_same_length(self):
        df = make_trending_up()
        result = adx(df.high, df.low, df.close)
        assert len(result) == len(df)

    def test_trending_higher_adx_than_ranging(self):
        # Use a smaller amplitude ranging market so ADX stays below the cap
        # Both markets may hit 60 when trend is very strong — compare mid-series
        trend = make_trending_up(n=60, step=0.5)   # gentle trend, won't peg at 60
        rng = make_ranging(n=60, amplitude=3.0)     # tight range, low ADX
        adx_t = adx(trend.high, trend.low, trend.close)
        adx_r = adx(rng.high, rng.low, rng.close)
        # Compare mid-range so neither is clamped at 60
        t_vals = adx_t[~np.isnan(adx_t)]
        r_vals = adx_r[~np.isnan(adx_r)]
        assert len(t_vals) > 0 and len(r_vals) > 0
        assert np.mean(t_vals) > np.mean(r_vals)


# ─── Volume Anomaly ───────────────────────────────────────────────────────────

class TestVolumeAnomaly:
    def test_range_0_to_3(self):
        df = make_volatile()
        result = volume_anomaly(df.tick_volume)
        valid = result[~np.isnan(result)]
        assert np.all(valid >= 0)
        assert np.all(valid <= 3.0)

    def test_returns_same_length(self):
        df = make_trending_up()
        result = volume_anomaly(df.tick_volume)
        assert len(result) == len(df)

    def test_uniform_volume_near_1(self):
        """Uniform tick volume → anomaly ratio = 1.0."""
        tv = np.full(50, 100.0)
        result = volume_anomaly(tv)
        valid = result[~np.isnan(result)]
        assert valid[-1] == pytest.approx(1.0, abs=0.05)

    def test_spike_detected(self):
        """Last bar volume 3x normal → spike significantly above 1.0."""
        tv = np.full(50, 100.0)
        tv[-1] = 300.0
        result = volume_anomaly(tv)
        # SMA(20) includes the spike bar itself, so ratio < 3.0;
        # but it should still be well above the neutral value of 1.0
        assert result[-1] > 2.0

    def test_zero_tick_quality_returns_neutral(self):
        """tick_qual=0 → all spikes suppressed to 1.0."""
        tv = np.full(50, 100.0)
        tv[-1] = 300.0
        result = volume_anomaly(tv, tick_qual=0.0)
        assert result[-1] == pytest.approx(1.0, abs=0.1)


# ─── ATR ─────────────────────────────────────────────────────────────────────

class TestATR:
    def test_returns_same_length(self):
        df = make_volatile()
        result = atr(df.high, df.low, df.close)
        assert len(result) == len(df)

    def test_no_negative_values(self):
        df = make_volatile()
        result = atr(df.high, df.low, df.close)
        assert np.all(result[~np.isnan(result)] >= 0)

    def test_volatile_higher_atr(self):
        vol = make_volatile()
        rng = make_ranging(amplitude=1.0)
        atr_v = atr(vol.high, vol.low, vol.close)
        atr_r = atr(rng.high, rng.low, rng.close)
        v_last = atr_v[~np.isnan(atr_v)][-1]
        r_last = atr_r[~np.isnan(atr_r)][-1]
        assert v_last > r_last

    def test_constant_candles_consistent_atr(self):
        """If every candle is identical, ATR should be constant (non-nan) after warmup."""
        n = 50
        h = np.full(n, 2010.0)
        l = np.full(n, 1990.0)
        c = np.full(n, 2000.0)
        result = atr(h, l, c)
        valid = result[~np.isnan(result)]
        assert len(valid) > 0
        # All valid ATRs should be approximately 20
        assert np.all(np.abs(valid - 20.0) < 1.0)


# ─── RSI ─────────────────────────────────────────────────────────────────────

class TestRSI:
    def test_range_0_to_100(self):
        for df in [make_trending_up(), make_trending_down(), make_ranging()]:
            result = rsi(df.close)
            valid = result[~np.isnan(result)]
            assert np.all(valid >= 0)
            assert np.all(valid <= 100)

    def test_returns_same_length(self):
        df = make_trending_up()
        result = rsi(df.close)
        assert len(result) == len(df)

    def test_uptrend_rsi_above_50(self):
        df = make_trending_up()
        result = rsi(df.close)
        valid = result[~np.isnan(result)]
        assert valid[-1] > 50

    def test_downtrend_rsi_below_50(self):
        df = make_trending_down()
        result = rsi(df.close)
        valid = result[~np.isnan(result)]
        assert valid[-1] < 50

    def test_constant_prices_rsi_undefined_or_neutral(self):
        """Constant price = no movement → RSI undefined or neutral."""
        c = np.full(30, 2000.0)
        result = rsi(c)
        valid = result[~np.isnan(result)]
        # Should either be empty or 100 (no losses)
        if len(valid) > 0:
            assert valid[-1] == pytest.approx(100.0)


# ─── EMA Cross ───────────────────────────────────────────────────────────────

class TestEMACross:
    def test_returns_minus1_0_or_1(self):
        df = make_volatile()
        result = ema_cross(df.close)
        assert set(np.unique(result)).issubset({-1.0, 0.0, 1.0})

    def test_returns_same_length(self):
        df = make_trending_up()
        result = ema_cross(df.close)
        assert len(result) == len(df)

    def test_uptrend_bullish_signal(self):
        df = make_trending_up(n=100)
        result = ema_cross(df.close)
        # After warmup, uptrend should show bullish (+1)
        assert result[-1] == 1.0

    def test_downtrend_bearish_signal(self):
        df = make_trending_down(n=100)
        result = ema_cross(df.close)
        assert result[-1] == -1.0


# ─── Price vs EMA50 ──────────────────────────────────────────────────────────

class TestPriceVsEMA50:
    def test_returns_minus1_0_or_1(self):
        df = make_volatile()
        result = price_vs_ema50(df.close)
        assert set(np.unique(result)).issubset({-1.0, 0.0, 1.0})

    def test_returns_same_length(self):
        df = make_trending_up()
        result = price_vs_ema50(df.close)
        assert len(result) == len(df)

    def test_sustained_uptrend_above_ema(self):
        df = make_trending_up(n=150)
        result = price_vs_ema50(df.close)
        # After 50+ bars of uptrend, price should be above EMA50
        assert result[-1] == 1.0

    def test_sustained_downtrend_below_ema(self):
        df = make_trending_down(n=150)
        result = price_vs_ema50(df.close)
        assert result[-1] == -1.0


# ─── Candle Structure ─────────────────────────────────────────────────────────

class TestCandleStructure:
    def test_returns_minus1_0_or_1(self):
        df = make_volatile()
        result = candle_structure(df.close, df.open)
        assert set(np.unique(result)).issubset({-1.0, 0.0, 1.0})

    def test_returns_same_length(self):
        df = make_trending_up()
        result = candle_structure(df.close, df.open)
        assert len(result) == len(df)

    def test_3_bull_candles_gives_plus1(self):
        n = 20
        c = np.array([2000.0 + i for i in range(n)])
        o = c - 0.5
        result = candle_structure(c, o, consecutive=3)
        assert result[-1] == 1.0

    def test_3_bear_candles_gives_minus1(self):
        n = 20
        c = np.array([2020.0 - i for i in range(n)])
        o = c + 0.5
        result = candle_structure(c, o, consecutive=3)
        assert result[-1] == -1.0

    def test_mixed_gives_zero(self):
        # Alternating up/down
        c = np.array([2000.0, 2001.0, 2000.5, 2001.5, 2001.0,
                       2002.0, 2001.5, 2002.5, 2002.0, 2003.0])
        o = np.array([1999.5, 2001.5, 2000.0, 2001.0, 2002.0,
                       2001.5, 2002.0, 2001.5, 2002.5, 2002.0])
        result = candle_structure(c, o, consecutive=3)
        # Mixed pattern shouldn't end in streak
        assert result[-1] == 0.0


# ─── Zero-overlap audit ───────────────────────────────────────────────────────

class TestZeroOverlap:
    """Verify that FuzzyBrain and ClusterEngine inputs are completely disjoint."""

    FUZZY_INPUTS = {"Volatility_Regime", "Tail_Risk", "Tick_Activity_Flow",
                    "ADX_Strength", "Tick_Activity_Spike"}

    CLUSTER_INPUTS = {"RSI", "EMA_Cross", "Price_vs_EMA50", "Candle_Structure"}

    def test_no_overlap(self):
        intersection = self.FUZZY_INPUTS & self.CLUSTER_INPUTS
        assert intersection == set(), f"Overlap detected: {intersection}"

    def test_all_fuzzy_inputs_returned(self):
        df_m30 = make_trending_up(n=100)
        df_h1 = make_trending_up(n=200)
        result = compute_fuzzy_inputs(df_m30, df_h1,
                                       current_spread=10.0, median_spread=10.0)
        assert set(result.keys()) == self.FUZZY_INPUTS

    def test_all_cluster_inputs_returned(self):
        df_m30 = make_trending_up(n=100)
        result = compute_cluster_inputs(df_m30)
        assert set(result.keys()) == self.CLUSTER_INPUTS


# ─── compute_fuzzy_inputs ─────────────────────────────────────────────────────

class TestComputeFuzzyInputs:
    def test_all_values_in_spec_range(self):
        df_m30 = make_volatile()
        df_h1 = make_volatile(n=200)
        inputs = compute_fuzzy_inputs(df_m30, df_h1, 10.0, 10.0)

        assert 0.0 <= inputs["Volatility_Regime"] <= 5.0
        assert 0.0 <= inputs["Tail_Risk"] <= 5.0
        assert -1.0 <= inputs["Tick_Activity_Flow"] <= 1.0
        assert 0.0 <= inputs["ADX_Strength"] <= 60.0
        assert 0.0 <= inputs["Tick_Activity_Spike"] <= 3.0

    def test_wide_spread_suppresses_tick_inputs(self):
        """With spread=2x median, tick-based inputs should be near-neutral."""
        df_m30 = make_trending_up(n=100)
        df_h1 = make_trending_up(n=200)
        normal = compute_fuzzy_inputs(df_m30, df_h1, 10.0, 10.0)
        wide = compute_fuzzy_inputs(df_m30, df_h1, 20.0, 10.0)  # 2x spread → tq=0

        # Flow should collapse to 0
        assert abs(wide["Tick_Activity_Flow"]) < abs(normal["Tick_Activity_Flow"]) + 1e-9
        # Spike should collapse toward 1.0 (neutral)
        assert abs(wide["Tick_Activity_Spike"] - 1.0) <= abs(normal["Tick_Activity_Spike"] - 1.0) + 1e-9


# ─── compute_cluster_inputs ───────────────────────────────────────────────────

class TestComputeClusterInputs:
    def test_rsi_in_range(self):
        df = make_trending_up(n=100)
        result = compute_cluster_inputs(df)
        assert 0.0 <= result["RSI"] <= 100.0

    def test_ema_cross_discrete(self):
        df = make_trending_up(n=100)
        result = compute_cluster_inputs(df)
        assert result["EMA_Cross"] in (-1.0, 0.0, 1.0)

    def test_price_vs_ema50_discrete(self):
        df = make_trending_up(n=150)
        result = compute_cluster_inputs(df)
        assert result["Price_vs_EMA50"] in (-1.0, 0.0, 1.0)

    def test_candle_structure_discrete(self):
        df = make_trending_up(n=100)
        result = compute_cluster_inputs(df)
        assert result["Candle_Structure"] in (-1.0, 0.0, 1.0)
