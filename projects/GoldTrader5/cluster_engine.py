"""
ClusterEngine v2 — Direction Scorer.

ROLE: Determine market direction (LONG / SHORT / FLAT).
      NOT assess setup quality (that's FuzzyBrain's job).

4 Dimensions (ZERO overlap with FuzzyBrain):
  1. RSI Momentum     — RSI < 40 → +1 bull, RSI > 60 → -1 bear, else 0
  2. EMA Cross        — EMA9 vs EMA21
  3. Price vs EMA50   — Close vs EMA50
  4. Candle Structure — 3+ consecutive bull/bear candles

Scoring:
  score = (bullish_votes - bearish_votes) / 4   → [-1, +1]
  direction = LONG (score > 0), SHORT (score < 0), FLAT (score == 0)

Output:
  direction:  str "LONG" | "SHORT" | "FLAT"
  score:      float [-1, +1]
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

DIRECTION_LONG  = "LONG"
DIRECTION_SHORT = "SHORT"
DIRECTION_FLAT  = "FLAT"

# Number of dimensions
_N_DIMS = 4


@dataclass(frozen=True)
class ClusterResult:
    direction: str          # "LONG" | "SHORT" | "FLAT"
    score: float            # [-1, +1]  raw (buy-sell)/4
    bullish_hits: int       # count of +1 votes
    bearish_hits: int       # count of -1 votes
    neutral_hits: int       # count of 0 votes


def _rsi_vote(rsi_value: float) -> int:
    """
    RSI Momentum vote.
    < 40  → bullish (+1): oversold momentum reversal opportunity
    > 60  → bearish (-1): overbought
    40-60 → neutral (0)
    """
    if rsi_value < 40.0:
        return 1
    if rsi_value > 60.0:
        return -1
    return 0


def _ema_cross_vote(ema_cross_signal: float) -> int:
    """
    EMA Cross vote. Accepts the output of quant_math.ema_cross() directly.
    +1 (fast > slow) → bullish
    -1 (fast < slow) → bearish
     0 (near)        → neutral
    """
    if ema_cross_signal > 0:
        return 1
    if ema_cross_signal < 0:
        return -1
    return 0


def _price_ema50_vote(price_vs_ema50_signal: float) -> int:
    """
    Price vs EMA50 vote. Accepts the output of quant_math.price_vs_ema50() directly.
    +1 (above) → bullish
    -1 (below) → bearish
     0 (near)  → neutral
    """
    if price_vs_ema50_signal > 0:
        return 1
    if price_vs_ema50_signal < 0:
        return -1
    return 0


def _candle_structure_vote(candle_signal: float) -> int:
    """
    Candle structure vote. Accepts the output of quant_math.candle_structure() directly.
    +1 (3+ bull streak) → bullish
    -1 (3+ bear streak) → bearish
     0 (mixed)          → neutral
    """
    if candle_signal > 0:
        return 1
    if candle_signal < 0:
        return -1
    return 0


def infer(
    rsi: float,
    ema_cross: float,
    price_vs_ema50: float,
    candle_structure: float,
) -> ClusterResult:
    """
    Compute cluster direction from 4 dimension votes.

    Args:
        rsi:             Latest RSI value [0, 100]
        ema_cross:       Latest EMA cross signal {-1, 0, +1}
        price_vs_ema50:  Latest price vs EMA50 signal {-1, 0, +1}
        candle_structure: Latest candle structure signal {-1, 0, +1}

    Returns:
        ClusterResult with direction, score, and vote breakdown.
    """
    votes = [
        _rsi_vote(rsi),
        _ema_cross_vote(ema_cross),
        _price_ema50_vote(price_vs_ema50),
        _candle_structure_vote(candle_structure),
    ]

    bullish = sum(1 for v in votes if v == 1)
    bearish = sum(1 for v in votes if v == -1)
    neutral = sum(1 for v in votes if v == 0)

    score = (bullish - bearish) / _N_DIMS

    if score > 0:
        direction = DIRECTION_LONG
    elif score < 0:
        direction = DIRECTION_SHORT
    else:
        direction = DIRECTION_FLAT

    result = ClusterResult(
        direction=direction,
        score=round(score, 4),
        bullish_hits=bullish,
        bearish_hits=bearish,
        neutral_hits=neutral,
    )

    logger.debug(
        "ClusterEngine: rsi=%.1f ema_cross=%.0f pema=%.0f cstr=%.0f "
        "→ bull=%d bear=%d score=%.2f dir=%s",
        rsi, ema_cross, price_vs_ema50, candle_structure,
        bullish, bearish, score, direction,
    )

    return result


def infer_from_dict(inputs: dict[str, float]) -> ClusterResult:
    """Convenience wrapper accepting a dict (output of compute_cluster_inputs)."""
    return infer(
        rsi=inputs["RSI"],
        ema_cross=inputs["EMA_Cross"],
        price_vs_ema50=inputs["Price_vs_EMA50"],
        candle_structure=inputs["Candle_Structure"],
    )


def is_strong_cluster(result: ClusterResult, min_hits: int = 3) -> bool:
    """
    Returns True if bullish or bearish agreement reaches min_hits out of 4.
    Used for risk tier escalation (1% → 1.5%).
    """
    return result.bullish_hits >= min_hits or result.bearish_hits >= min_hits
