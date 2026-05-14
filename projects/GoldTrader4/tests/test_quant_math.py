"""Tests for QuantMathEngine."""
import numpy as np
import pandas as pd
import pytest

from quant_math import QuantMathEngine


@pytest.fixture
def engine():
    return QuantMathEngine(vol_window=5, semi_dev_window=10, obv_ema_period=3)


@pytest.fixture
def sample_df():
    """Generate synthetic OHLCV data."""
    np.random.seed(42)
    n = 50
    close = 2000 + np.cumsum(np.random.randn(n) * 5)
    high = close + np.abs(np.random.randn(n) * 3)
    low = close - np.abs(np.random.randn(n) * 3)
    opn = close + np.random.randn(n) * 1
    volume = np.random.randint(100, 10000, n).astype(float)

    df = pd.DataFrame({
        "open": opn,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })
    return df


class TestSemiDeviation:
    def test_returns_float(self, engine, sample_df):
        result = engine.semi_deviation(sample_df)
        assert isinstance(result, float)

    def test_non_negative(self, engine, sample_df):
        result = engine.semi_deviation(sample_df)
        assert result >= 0

    def test_zero_when_all_positive(self, engine):
        df = pd.DataFrame({"close": np.linspace(100, 200, 20)})
        result = engine.semi_deviation(df)
        assert result == 0.0

    def test_insufficient_data(self, engine):
        df = pd.DataFrame({"close": [100, 101]})
        result = engine.semi_deviation(df)
        assert result == 0.0


class TestVolatility:
    def test_garman_klass_returns_series(self, engine, sample_df):
        result = engine.garman_klass_vol(sample_df)
        assert isinstance(result, pd.Series)
        assert len(result) == len(sample_df)

    def test_parkinson_returns_series(self, engine, sample_df):
        result = engine.parkinson_vol(sample_df)
        assert isinstance(result, pd.Series)
        assert len(result) == len(sample_df)

    def test_ensemble_positive(self, engine, sample_df):
        result = engine.ensemble_volatility(sample_df)
        assert result > 0

    def test_ensemble_is_average(self, engine, sample_df):
        gk = engine.garman_klass_vol(sample_df).dropna().iloc[-1]
        pk = engine.parkinson_vol(sample_df).dropna().iloc[-1]
        ens = engine.ensemble_volatility(sample_df)
        assert abs(ens - (gk + pk) / 2) < 1e-10


class TestOBV:
    def test_obv_length(self, engine, sample_df):
        result = engine.obv(sample_df)
        assert len(result) == len(sample_df)

    def test_obv_starts_zero(self, engine, sample_df):
        result = engine.obv(sample_df)
        assert result.iloc[0] == 0.0

    def test_obv_trend_values(self, engine, sample_df):
        result = engine.obv_trend(sample_df)
        assert result in ("ACCUMULATION", "LIQUIDATION", "NEUTRAL")

    def test_obv_flow_score_range(self, engine, sample_df):
        result = engine.obv_flow_score(sample_df)
        assert -1.0 <= result <= 1.0

    def test_accumulation_on_rising(self, engine):
        df = pd.DataFrame({
            "close": np.linspace(100, 150, 30),
            "open": np.linspace(99, 149, 30),
            "high": np.linspace(101, 151, 30),
            "low": np.linspace(98, 148, 30),
            "volume": [1000.0] * 30,
        })
        assert engine.obv_trend(df) == "ACCUMULATION"


class TestComputeAll:
    def test_returns_dict(self, engine, sample_df):
        result = engine.compute_all(sample_df)
        assert isinstance(result, dict)
        assert "semi_deviation" in result
        assert "ensemble_volatility" in result
        assert "obv_trend" in result
        assert "obv_flow_score" in result
