"""
PositionManager — 3-step trailing stop (BE / S1 / S2).

Runs every 2 seconds in main thread.
Uses ATR-based thresholds from config.
Anti-spam: only sends MODIFY if new SL differs by >= MIN_TRAIL_STEP_POINTS.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional

from config import (
    TRAIL_BE_ATR, TRAIL_S1_ATR, TRAIL_S2_ATR,
    TRAIL_S1_DIST_ATR, TRAIL_S2_DIST_ATR,
    TRAIL_BE_BUFFER_POINTS, MIN_TRAIL_STEP_POINTS,
)
from account_adapter import AccountAdapter
from mt5_execution import MT5Execution

logger = logging.getLogger(__name__)


class TrailStep(Enum):
    NONE = auto()
    BE   = auto()   # Break-even
    S1   = auto()   # Step 1 trailing
    S2   = auto()   # Step 2 tight trailing


@dataclass
class ManagedPosition:
    ticket:      int
    direction:   str        # "LONG" | "SHORT"
    entry_price: float
    lot:         float
    current_sl:  float
    atr_at_entry: float     # ATR value at entry (used for all step calculations)
    trail_step:  TrailStep = TrailStep.NONE


class PositionManager:
    """
    Manages a single open position with 3-step trailing SL.
    Called every 2 seconds from main loop.
    """

    def __init__(self, execution: MT5Execution, adapter: AccountAdapter):
        self.execution = execution
        self.adapter   = adapter

    def trail(self, pos: ManagedPosition, current_price: float) -> ManagedPosition:
        """
        Evaluate and apply trailing logic.
        Returns updated ManagedPosition (immutable-style update via dataclass replacement).

        Args:
            pos:           Current position state
            current_price: Latest bid (LONG) or ask (SHORT) price
        """
        atr   = pos.atr_at_entry
        point = self.adapter.point

        profit_dist = (
            current_price - pos.entry_price
            if pos.direction == "LONG"
            else pos.entry_price - current_price
        )

        # Determine new SL based on step thresholds
        new_sl: Optional[float] = None
        new_step = pos.trail_step

        # ── Step 2 (tight trail, highest priority) ────────────────────────────
        if profit_dist >= atr * TRAIL_S2_ATR:
            trail_dist = atr * TRAIL_S2_DIST_ATR
            if pos.direction == "LONG":
                candidate = current_price - trail_dist
            else:
                candidate = current_price + trail_dist

            if _improves_sl(candidate, pos.current_sl, pos.direction):
                new_sl = candidate
                new_step = TrailStep.S2

        # ── Step 1 (wider trail) ──────────────────────────────────────────────
        elif profit_dist >= atr * TRAIL_S1_ATR:
            trail_dist = atr * TRAIL_S1_DIST_ATR
            if pos.direction == "LONG":
                candidate = current_price - trail_dist
            else:
                candidate = current_price + trail_dist

            if _improves_sl(candidate, pos.current_sl, pos.direction):
                new_sl = candidate
                new_step = TrailStep.S1

        # ── Break-even ────────────────────────────────────────────────────────
        elif profit_dist >= atr * TRAIL_BE_ATR and pos.trail_step == TrailStep.NONE:
            buffer = TRAIL_BE_BUFFER_POINTS * point
            if pos.direction == "LONG":
                candidate = pos.entry_price + buffer
            else:
                candidate = pos.entry_price - buffer

            if _improves_sl(candidate, pos.current_sl, pos.direction):
                new_sl = candidate
                new_step = TrailStep.BE

        # ── Send MODIFY only if change > anti-spam threshold ─────────────────
        if new_sl is not None:
            min_step = MIN_TRAIL_STEP_POINTS * point
            sl_delta = abs(new_sl - pos.current_sl)

            if sl_delta >= min_step:
                new_sl_norm = self.adapter.normalize_price(new_sl)
                ok = self.execution.modify_sl(pos.ticket, new_sl_norm)
                if ok:
                    logger.info(
                        "TRAIL %s→%s: ticket=%d sl %.4f→%.4f (profit=%.4f atr=%.4f)",
                        pos.trail_step.name, new_step.name,
                        pos.ticket, pos.current_sl, new_sl_norm,
                        profit_dist, atr,
                    )
                    return ManagedPosition(
                        ticket=pos.ticket,
                        direction=pos.direction,
                        entry_price=pos.entry_price,
                        lot=pos.lot,
                        current_sl=new_sl_norm,
                        atr_at_entry=pos.atr_at_entry,
                        trail_step=new_step,
                    )
            else:
                logger.debug(
                    "TRAIL anti-spam: delta=%.4f < min=%.4f (ticket=%d)",
                    sl_delta, min_step, pos.ticket,
                )

        return pos  # No change

    def build_position(
        self,
        ticket: int,
        direction: str,
        entry_price: float,
        lot: float,
        sl_price: float,
        atr_value: float,
    ) -> ManagedPosition:
        """Create a new ManagedPosition from a freshly opened trade."""
        return ManagedPosition(
            ticket=ticket,
            direction=direction,
            entry_price=entry_price,
            lot=lot,
            current_sl=sl_price,
            atr_at_entry=atr_value,
            trail_step=TrailStep.NONE,
        )


def _improves_sl(candidate: float, current_sl: float, direction: str) -> bool:
    """Returns True if candidate SL is better (more protective) than current."""
    if direction == "LONG":
        return candidate > current_sl   # SL should move UP for longs
    return candidate < current_sl      # SL should move DOWN for shorts
