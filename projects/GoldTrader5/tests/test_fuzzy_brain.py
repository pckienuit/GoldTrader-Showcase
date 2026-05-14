"""
Tests for fuzzy_brain.py.
Validates: output ranges, quality assessment (not direction), edge cases.
"""

import pytest
import numpy as np

from fuzzy_brain import infer, infer_from_dict


# ─── Helpers ─────────────────────────────────────────────────────────────────

def make_inputs(
    vol=2.5, tail=2.0, flow=0.0, adx=30.0, spike=1.0
) -> dict:
    return {
        "Volatility_Regime": vol,
        "Tail_Risk": tail,
        "Tick_Activity_Flow": flow,
        "ADX_Strength": adx,
        "Tick_Activity_Spike": spike,
    }


# ─── Output Ranges ────────────────────────────────────────────────────────────

class TestOutputRanges:
    def test_quality_score_between_0_and_100(self):
        score, conf = infer(2.5, 1.0, 0.0, 35.0, 1.0)
        assert 0.0 <= score <= 100.0

    def test_confidence_between_0_and_1(self):
        _, conf = infer(2.5, 1.0, 0.0, 35.0, 1.0)
        assert 0.0 <= conf <= 1.0

    def test_various_inputs_all_in_range(self):
        """Sweep multiple combinations."""
        test_cases = [
            (0.0, 0.0,  0.0,  0.0, 0.0),
            (5.0, 5.0,  1.0, 60.0, 3.0),
            (5.0, 5.0, -1.0, 60.0, 3.0),
            (2.5, 2.5,  0.0, 30.0, 1.5),
            (1.0, 0.5,  0.8, 45.0, 1.2),
            (4.0, 4.0, -0.8, 10.0, 2.5),
        ]
        for vol, tail, flow, adx, spike in test_cases:
            score, conf = infer(vol, tail, flow, adx, spike)
            assert 0.0 <= score <= 100.0, f"score={score} out of range"
            assert 0.0 <= conf <= 1.0, f"conf={conf} out of range"

    def test_infer_from_dict_matches_infer(self):
        inputs = make_inputs(vol=2.0, tail=1.0, flow=0.5, adx=40.0, spike=1.2)
        score1, conf1 = infer_from_dict(inputs)
        score2, conf2 = infer(2.0, 1.0, 0.5, 40.0, 1.2)
        assert score1 == pytest.approx(score2, abs=0.01)
        assert conf1 == pytest.approx(conf2, abs=0.01)


# ─── Quality Assessment Logic ─────────────────────────────────────────────────

class TestQualityLogic:
    """
    FuzzyBrain assesses SETUP QUALITY, not direction.
    Both LONG and SHORT setups should score high when conditions are good.
    """

    def test_strong_adx_low_risk_high_quality(self):
        """ADX strong + tail risk low + medium vol → EXCELLENT setup."""
        score, conf = infer(
            volatility_regime=2.5, tail_risk=0.5,
            tick_activity_flow=0.7, adx_strength=50.0,
            tick_activity_spike=1.2,
        )
        assert score > 60.0, f"Expected high quality, got {score:.1f}"

    def test_weak_adx_no_activity_poor_quality(self):
        """ADX weak + no flow + low spike → POOR setup."""
        score, conf = infer(
            volatility_regime=1.0, tail_risk=1.0,
            tick_activity_flow=0.0, adx_strength=5.0,
            tick_activity_spike=0.3,
        )
        assert score < 45.0, f"Expected low quality, got {score:.1f}"

    def test_high_tail_risk_high_vol_poor_quality(self):
        """High tail risk + high vol → dangerous → POOR."""
        score, conf = infer(
            volatility_regime=4.5, tail_risk=4.5,
            tick_activity_flow=0.0, adx_strength=30.0,
            tick_activity_spike=2.5,
        )
        assert score < 50.0, f"Expected below-average quality, got {score:.1f}"

    def test_quality_not_direction(self):
        """
        Symmetric: positive and negative flow with same magnitude
        should produce similar quality scores (quality is agnostic to direction).
        """
        pos_score, _ = infer(2.5, 1.0,  0.8, 45.0, 1.3)
        neg_score, _ = infer(2.5, 1.0, -0.8, 45.0, 1.3)
        # Should be within 15 points of each other
        assert abs(pos_score - neg_score) < 15.0, (
            f"FuzzyBrain appears direction-biased: pos={pos_score:.1f}, neg={neg_score:.1f}"
        )

    def test_strong_flow_and_strong_adx_excellent(self):
        """High directionality + strong trend → EXCELLENT."""
        score, _ = infer(
            volatility_regime=2.0, tail_risk=0.5,
            tick_activity_flow=0.9, adx_strength=52.0,
            tick_activity_spike=1.4,
        )
        assert score > 65.0, f"Expected excellent quality, got {score:.1f}"

    def test_medium_conditions_average_quality(self):
        """Neutral inputs should produce mid-range quality."""
        score, conf = infer(2.5, 2.5, 0.0, 27.0, 1.3)
        assert 30.0 < score < 75.0, f"Expected average quality, got {score:.1f}"


# ─── Confidence Semantics (firing_strength = nguong mo thuc) ─────────────────

class TestConfidence:
    def test_confidence_in_range(self):
        """firing_strength must always be in [0, 1]."""
        for vol, tail, flow, adx, spike in [
            (2.5, 2.5, 0.0, 27.0, 1.3),
            (2.0, 0.5, 0.9, 52.0, 1.4),
            (1.0, 1.0, 0.0,  5.0, 0.3),
            (0.0, 0.0, 0.0,  0.0, 0.0),
            (5.0, 5.0, 1.0, 60.0, 3.0),
        ]:
            _, conf = infer(vol, tail, flow, adx, spike)
            assert 0.0 <= conf <= 1.0, f"conf={conf} out of [0,1]"

    def test_strong_setup_nonzero_confidence(self):
        """Strong, clear inputs → rules fire → firing_strength > 0."""
        _, conf = infer(2.0, 0.5, 0.9, 52.0, 1.4)  # strong ADX, low risk
        assert conf > 0.0, "Expected non-zero firing_strength for clear input"

    def test_clear_poor_setup_nonzero_confidence(self):
        """Clearly poor setup → rules fire for POOR → firing_strength > 0."""
        _, conf = infer(4.5, 4.5, 0.0, 5.0, 0.3)  # high vol+tail, weak ADX
        assert conf > 0.0, "Expected non-zero firing_strength for clear POOR input"

    def test_threshold_passable_for_strong_setup(self):
        """A strong setup should produce firing_strength >= MIN_FUZZY_CONFIDENCE (0.20)."""
        from config import MIN_FUZZY_CONFIDENCE
        _, conf = infer(1.0, 0.5, 0.5, 50.0, 1.3)  # ADX strong, low risk
        # firing_strength >= threshold means signal passes
        assert conf >= MIN_FUZZY_CONFIDENCE, (
            f"Strong setup confidence {conf:.4f} < threshold {MIN_FUZZY_CONFIDENCE}"
        )


# ─── Input Clamping ───────────────────────────────────────────────────────────

class TestInputClamping:
    def test_inputs_outside_range_clamped(self):
        """Values outside universe bounds should be clamped, not raise."""
        score, conf = infer(
            volatility_regime=-1.0,    # below 0 → clamp to 0
            tail_risk=10.0,            # above 5 → clamp to 5
            tick_activity_flow=2.0,    # above 1 → clamp to 1
            adx_strength=100.0,        # above 60 → clamp to 60
            tick_activity_spike=-1.0,  # below 0 → clamp to 0
        )
        assert 0.0 <= score <= 100.0
        assert 0.0 <= conf <= 1.0

    def test_boundary_values_dont_crash(self):
        """Exact boundary values are valid."""
        for vol, tail, flow, adx, spike in [
            (0.0, 0.0, -1.0, 0.0, 0.0),
            (5.0, 5.0,  1.0, 60.0, 3.0),
        ]:
            score, conf = infer(vol, tail, flow, adx, spike)
            assert 0.0 <= score <= 100.0

    def test_all_zeros_returns_valid(self):
        score, conf = infer(0.0, 0.0, 0.0, 0.0, 0.0)
        assert 0.0 <= score <= 100.0
        assert 0.0 <= conf <= 1.0

    def test_all_max_returns_valid(self):
        score, conf = infer(5.0, 5.0, 1.0, 60.0, 3.0)
        assert 0.0 <= score <= 100.0
        assert 0.0 <= conf <= 1.0


# ─── Monotone behaviour checks ────────────────────────────────────────────────

class TestMonotoneBehavior:
    def test_increasing_adx_improves_quality(self):
        """Higher ADX (more trend) should generally improve quality, all else equal."""
        score_weak, _ = infer(2.0, 1.0, 0.5, 5.0, 1.2)
        score_strong, _ = infer(2.0, 1.0, 0.5, 55.0, 1.2)
        assert score_strong > score_weak

    def test_increasing_tail_risk_degrades_quality(self):
        """Higher tail risk should lower quality, all else equal."""
        score_low_risk, _ = infer(2.0, 0.5, 0.5, 40.0, 1.2)
        score_high_risk, _ = infer(2.0, 4.5, 0.5, 40.0, 1.2)
        assert score_high_risk < score_low_risk

    def test_extreme_vol_with_high_tail_degrades(self):
        """Extreme vol + high tail should score worse than moderate conditions."""
        score_moderate, _ = infer(2.0, 1.0, 0.0, 30.0, 1.0)
        score_extreme, _ = infer(5.0, 5.0, 0.0, 30.0, 3.0)
        assert score_extreme < score_moderate
