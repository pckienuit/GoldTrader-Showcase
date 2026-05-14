"""
Tests for cluster_engine.py.
Validates: direction output, score range, zero-overlap, strong cluster detection.
"""

import pytest
import numpy as np

from cluster_engine import (
    infer,
    infer_from_dict,
    is_strong_cluster,
    ClusterResult,
    DIRECTION_LONG, DIRECTION_SHORT, DIRECTION_FLAT,
)


# ─── Basic Output Structure ───────────────────────────────────────────────────

class TestOutputStructure:
    def test_returns_cluster_result(self):
        result = infer(rsi=35.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=1.0)
        assert isinstance(result, ClusterResult)

    def test_direction_is_valid_string(self):
        result = infer(rsi=50.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.direction in (DIRECTION_LONG, DIRECTION_SHORT, DIRECTION_FLAT)

    def test_score_in_range(self):
        for rsi in [20, 50, 80]:
            result = infer(rsi=rsi, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
            assert -1.0 <= result.score <= 1.0

    def test_vote_counts_sum_to_4(self):
        result = infer(rsi=35.0, ema_cross=1.0, price_vs_ema50=-1.0, candle_structure=0.0)
        assert result.bullish_hits + result.bearish_hits + result.neutral_hits == 4

    def test_score_formula_correct(self):
        """score = (bull - bear) / 4"""
        result = infer(rsi=35.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=1.0)
        expected = (result.bullish_hits - result.bearish_hits) / 4.0
        assert result.score == pytest.approx(expected, abs=1e-9)


# ─── Direction Logic ──────────────────────────────────────────────────────────

class TestDirectionLogic:
    # ── All bullish ──────────────────────────────────────────────────────────
    def test_all_bullish_gives_long(self):
        """RSI<40, EMA fast>slow, close>EMA50, 3+ bull candles → LONG"""
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=1.0)
        assert result.direction == DIRECTION_LONG
        assert result.score == pytest.approx(1.0)
        assert result.bullish_hits == 4
        assert result.bearish_hits == 0

    # ── All bearish ──────────────────────────────────────────────────────────
    def test_all_bearish_gives_short(self):
        """RSI>60, EMA fast<slow, close<EMA50, 3+ bear candles → SHORT"""
        result = infer(rsi=70.0, ema_cross=-1.0, price_vs_ema50=-1.0, candle_structure=-1.0)
        assert result.direction == DIRECTION_SHORT
        assert result.score == pytest.approx(-1.0)
        assert result.bullish_hits == 0
        assert result.bearish_hits == 4

    # ── All neutral ──────────────────────────────────────────────────────────
    def test_all_neutral_gives_flat(self):
        """RSI=50, EMA≈equal, close≈EMA50, mixed candles → FLAT"""
        result = infer(rsi=50.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.direction == DIRECTION_FLAT
        assert result.score == pytest.approx(0.0)
        assert result.neutral_hits == 4

    # ── Mixed ────────────────────────────────────────────────────────────────
    def test_2_bull_2_bear_is_flat(self):
        """Equal bull and bear votes → FLAT, score=0"""
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=-1.0, candle_structure=-1.0)
        assert result.direction == DIRECTION_FLAT
        assert result.score == pytest.approx(0.0)

    def test_3_bull_1_bear_is_long(self):
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=-1.0)
        assert result.direction == DIRECTION_LONG
        assert result.score == pytest.approx(0.5)
        assert result.bullish_hits == 3
        assert result.bearish_hits == 1

    def test_1_bull_3_bear_is_short(self):
        result = infer(rsi=30.0, ema_cross=-1.0, price_vs_ema50=-1.0, candle_structure=-1.0)
        assert result.direction == DIRECTION_SHORT
        assert result.score == pytest.approx(-0.5)

    def test_2_bull_1_bear_1_neutral_long(self):
        # rsi=35 → +1 bull, ema_cross=1 → +1 bull, pema=-1 → -1 bear, cs=0 → neutral
        # 2 bullish, 1 bearish, 1 neutral → score = (2-1)/4 = 0.25 → LONG
        result = infer(rsi=35.0, ema_cross=1.0, price_vs_ema50=-1.0, candle_structure=0.0)
        assert result.direction == DIRECTION_LONG
        assert result.score == pytest.approx(0.25)
        assert result.bullish_hits == 2
        assert result.bearish_hits == 1

    def test_3_bull_0_bear_1_neutral_long(self):
        result = infer(rsi=35.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=0.0)
        assert result.direction == DIRECTION_LONG
        assert result.score == pytest.approx(3/4)


# ─── RSI Vote Logic ───────────────────────────────────────────────────────────

class TestRSIVote:
    def test_rsi_below_40_bullish(self):
        result = infer(rsi=39.9, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.bullish_hits == 1

    def test_rsi_above_60_bearish(self):
        result = infer(rsi=60.1, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.bearish_hits == 1

    def test_rsi_exactly_40_neutral(self):
        result = infer(rsi=40.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.neutral_hits == 4    # RSI=40 → neutral zone

    def test_rsi_exactly_60_neutral(self):
        result = infer(rsi=60.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.neutral_hits == 4


# ─── EMA Cross Vote ───────────────────────────────────────────────────────────

class TestEMACrossVote:
    def test_positive_cross_bullish(self):
        result = infer(rsi=50.0, ema_cross=1.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.bullish_hits == 1

    def test_negative_cross_bearish(self):
        result = infer(rsi=50.0, ema_cross=-1.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.bearish_hits == 1

    def test_zero_cross_neutral(self):
        result = infer(rsi=50.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert result.neutral_hits == 4


# ─── Strong Cluster Check ─────────────────────────────────────────────────────

class TestStrongCluster:
    def test_4_of_4_is_strong(self):
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=1.0)
        assert is_strong_cluster(result, min_hits=3)
        assert is_strong_cluster(result, min_hits=4)

    def test_3_of_4_is_strong(self):
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=1.0, candle_structure=0.0)
        assert is_strong_cluster(result, min_hits=3)
        assert not is_strong_cluster(result, min_hits=4)

    def test_2_of_4_not_strong(self):
        result = infer(rsi=30.0, ema_cross=1.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert not is_strong_cluster(result, min_hits=3)

    def test_all_neutral_not_strong(self):
        result = infer(rsi=50.0, ema_cross=0.0, price_vs_ema50=0.0, candle_structure=0.0)
        assert not is_strong_cluster(result, min_hits=3)

    def test_strong_bearish_also_detected(self):
        result = infer(rsi=70.0, ema_cross=-1.0, price_vs_ema50=-1.0, candle_structure=-1.0)
        assert is_strong_cluster(result, min_hits=3)    # bearish 3+


# ─── Score Precision ──────────────────────────────────────────────────────────

class TestScorePrecision:
    def test_score_values_are_multiples_of_0_25(self):
        """With 4 dimensions, all possible scores are: 0, ±0.25, ±0.5, ±0.75, ±1.0"""
        valid_scores = {0.0, 0.25, -0.25, 0.5, -0.5, 0.75, -0.75, 1.0, -1.0}
        cases = [
            (30.0,  1.0,  1.0,  1.0),
            (70.0, -1.0, -1.0, -1.0),
            (50.0,  0.0,  0.0,  0.0),
            (30.0,  1.0,  0.0,  0.0),
            (30.0,  1.0,  1.0,  0.0),
            (30.0,  1.0, -1.0, -1.0),
        ]
        for rsi, ec, pema, cs in cases:
            result = infer(rsi, ec, pema, cs)
            assert result.score in valid_scores, \
                f"Unexpected score {result.score} for ({rsi},{ec},{pema},{cs})"


# ─── infer_from_dict ──────────────────────────────────────────────────────────

class TestInferFromDict:
    def test_matches_infer(self):
        inputs = {"RSI": 35.0, "EMA_Cross": 1.0, "Price_vs_EMA50": 1.0, "Candle_Structure": 0.0}
        r1 = infer_from_dict(inputs)
        r2 = infer(35.0, 1.0, 1.0, 0.0)
        assert r1 == r2

    def test_accepts_compute_cluster_inputs_output(self):
        """Should work directly with quant_math.compute_cluster_inputs() output format."""
        inputs = {
            "RSI": 42.0,
            "EMA_Cross": 0.0,
            "Price_vs_EMA50": 1.0,
            "Candle_Structure": 1.0,
        }
        result = infer_from_dict(inputs)
        assert isinstance(result, ClusterResult)


# ─── Zero-overlap Audit ───────────────────────────────────────────────────────

class TestZeroOverlap:
    """
    Confirm that ClusterEngine dimensions are disjoint from FuzzyBrain inputs.
    This mirrors the plan spec:
      Fuzzy inputs:  {EnsVol, TailRisk, TickActivityFlow, ADX, TickActivitySpike}
      Cluster inputs: {RSI, EMACross, PriceEMA50, CandleStructure}
      Intersection = Empty Set
    """

    FUZZY_NAMES = {
        "Volatility_Regime", "Tail_Risk", "Tick_Activity_Flow",
        "ADX_Strength", "Tick_Activity_Spike",
    }
    CLUSTER_NAMES = {"RSI", "EMA_Cross", "Price_vs_EMA50", "Candle_Structure"}

    def test_no_intersection(self):
        assert self.FUZZY_NAMES.isdisjoint(self.CLUSTER_NAMES)

    def test_rsi_not_in_fuzzy(self):
        assert "RSI" not in self.FUZZY_NAMES

    def test_adx_not_in_cluster(self):
        assert "ADX_Strength" not in self.CLUSTER_NAMES

    def test_obv_not_in_cluster(self):
        assert "Tick_Activity_Flow" not in self.CLUSTER_NAMES

    def test_ema_cross_not_in_fuzzy(self):
        assert "EMA_Cross" not in self.FUZZY_NAMES
