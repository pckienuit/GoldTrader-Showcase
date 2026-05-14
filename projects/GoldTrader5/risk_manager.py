"""
RiskManager — Multi-tier risk % selection.

Decides which risk tier to use based on:
  - Consecutive losses
  - Drawdown from peak
  - Cluster strength (score)

Uses AccountAdapter.calculate_lot() for the actual lot size.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from account_adapter import AccountAdapter
from config import (
    RISK_NORMAL_PCT,
    RISK_STRONG_CLUSTER_PCT,
    RISK_POST_LOSSES_PCT,
    RISK_HIGH_DD_PCT,
    CONSECUTIVE_LOSS_THRESHOLD,
    DD_HIGH_PCT,
    STRONG_CLUSTER_MIN_HITS,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskDecision:
    risk_pct: float
    tier_name: str
    lot: float      # 0.0 = skip trade
    reason: str


def select_risk_pct(
    consecutive_losses: int,
    drawdown_pct: float,
    cluster_bullish_hits: int,
    cluster_bearish_hits: int,
) -> tuple[float, str]:
    """
    Select risk tier in priority order (most conservative wins):

    Priority (high → low):
      1. DD > 5%          → 0.3%  (highest priority safety)
      2. 3+ consec losses → 0.5%
      3. Strong cluster   → 1.5%  (bonus only when safe)
      4. Normal           → 1.0%

    Returns (risk_pct, tier_name).
    """
    # P1: High drawdown — most restrictive
    if drawdown_pct >= DD_HIGH_PCT:
        return RISK_HIGH_DD_PCT, "HIGH_DD"

    # P2: Post-losses caution
    if consecutive_losses >= CONSECUTIVE_LOSS_THRESHOLD:
        return RISK_POST_LOSSES_PCT, "POST_LOSSES"

    # P3: Strong cluster (3 or 4 out of 4 agree)
    strong = max(cluster_bullish_hits, cluster_bearish_hits) >= STRONG_CLUSTER_MIN_HITS
    if strong:
        return RISK_STRONG_CLUSTER_PCT, "STRONG_CLUSTER"

    return RISK_NORMAL_PCT, "NORMAL"


class RiskManager:
    """
    Combines tier selection + AccountAdapter lot calculation.
    """

    def __init__(self, adapter: AccountAdapter):
        self.adapter = adapter

    def calculate(
        self,
        balance: float,
        sl_price_dist: float,
        consecutive_losses: int,
        drawdown_pct: float,
        cluster_bullish_hits: int,
        cluster_bearish_hits: int,
    ) -> RiskDecision:
        """
        Select risk tier and compute lot size.

        Args:
            balance:               Account balance (USD)
            sl_price_dist:         SL distance in price units (e.g. 1.50)
            consecutive_losses:    Current consecutive loss streak
            drawdown_pct:          DD from equity peak (0.05 = 5%)
            cluster_bullish_hits:  # of bullish cluster votes (0-4)
            cluster_bearish_hits:  # of bearish cluster votes (0-4)

        Returns:
            RiskDecision. If lot == 0.0, skip the trade.
        """
        risk_pct, tier = select_risk_pct(
            consecutive_losses, drawdown_pct,
            cluster_bullish_hits, cluster_bearish_hits,
        )

        lot = self.adapter.calculate_lot(balance, sl_price_dist, risk_pct)

        reason = (
            f"tier={tier} risk={risk_pct*100:.1f}% "
            f"balance={balance:.2f} sl_dist={sl_price_dist:.4f} → lot={lot}"
        )

        if lot == 0.0:
            reason = f"SKIP: {reason}"
            logger.warning(reason)
        else:
            logger.info(reason)

        return RiskDecision(
            risk_pct=risk_pct,
            tier_name=tier,
            lot=lot,
            reason=reason,
        )
