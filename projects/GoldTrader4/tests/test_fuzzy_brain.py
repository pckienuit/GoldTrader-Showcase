"""Tests for FuzzyBrain inference system."""
import pytest

from fuzzy_brain import FuzzyBrain


@pytest.fixture
def brain():
    return FuzzyBrain()


class TestFuzzyEvaluation:
    def test_returns_dict(self, brain):
        result = brain.evaluate(0.0, 0.0, 0.0, 1.0)
        assert isinstance(result, dict)
        assert "z_star" in result
        assert "direction" in result
        assert "confidence" in result

    def test_z_star_range(self, brain):
        result = brain.evaluate(0.0, 0.0, 0.0, 1.0)
        assert 0 <= result["z_star"] <= 100

    def test_backwardation_squeeze_bullish(self, brain):
        """Rule 1: Backwardation + Accumulation -> STRONG_BUY (LONG)."""
        result = brain.evaluate(
            term_structure=-1.5,
            real_rates=0.0,
            obv_flow=0.8,
            tail_risk=0.5,
        )
        assert result["direction"] == "LONG"
        assert result["z_star"] > 65

    def test_contango_trap_bearish(self, brain):
        """Rule 2: Steep Contango + Rising Positive -> STRONG_SELL (SHORT)."""
        result = brain.evaluate(
            term_structure=1.5,
            real_rates=2.0,
            obv_flow=0.0,
            tail_risk=1.0,
        )
        assert result["direction"] == "SHORT"
        assert result["z_star"] < 35

    def test_high_tail_risk_veto(self, brain):
        """Rule 4: High Tail Risk -> STRONG_SELL regardless."""
        result = brain.evaluate(
            term_structure=0.0,
            real_rates=0.0,
            obv_flow=0.5,
            tail_risk=4.5,
        )
        assert result["z_star"] < 35
        assert result["direction"] == "SHORT"

    def test_neutral_inputs_flat(self, brain):
        """Neutral inputs -> FLAT (Z* near 50)."""
        result = brain.evaluate(
            term_structure=0.0,
            real_rates=0.0,
            obv_flow=0.0,
            tail_risk=1.0,
        )
        assert result["direction"] == "FLAT"
        assert 35 <= result["z_star"] <= 65

    def test_macro_bull(self, brain):
        """Rule 3: Falling Negative + Accumulation + Low Risk -> BUY."""
        result = brain.evaluate(
            term_structure=0.0,
            real_rates=-2.0,
            obv_flow=0.8,
            tail_risk=0.3,
        )
        assert result["direction"] in ("LONG", "FLAT")
        assert result["z_star"] >= 50


class TestConfidence:
    def test_confidence_range(self, brain):
        result = brain.evaluate(0.0, 0.0, 0.0, 1.0)
        assert 0 <= result["confidence"] <= 1.0

    def test_extreme_inputs_high_confidence(self, brain):
        result = brain.evaluate(-2.0, -3.0, 1.0, 0.0)
        assert result["confidence"] > 0.3

    def test_neutral_low_confidence(self, brain):
        result = brain.evaluate(0.0, 0.0, 0.0, 1.0)
        assert result["confidence"] < 0.5


class TestInputClamping:
    def test_out_of_range_inputs(self, brain):
        """Should not crash with out-of-range inputs."""
        result = brain.evaluate(
            term_structure=10.0,
            real_rates=-10.0,
            obv_flow=5.0,
            tail_risk=100.0,
        )
        assert 0 <= result["z_star"] <= 100
