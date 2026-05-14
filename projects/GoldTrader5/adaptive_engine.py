"""
AdaptiveEngine — Safeguarded parameter adaptation using live trade results.

Design constraints (from implementation_plan.md §10):
  - MIN_TRADES = 100       : No learning before 100 trades
  - LEARNING_RATE = 0.02   : 2% per update (very slow)
  - LEARNING_DECAY = 0.995 : Rate decays over time (less aggressive)
  - REVERT_IF_WORSE = 30   : Auto-revert if 30 consecutive trades worse than baseline
  - BOUNDS enforced         : Parameters cannot exceed their allowed range

State persisted to JSON (models/adaptive_state.json) after every update.
Main thread reads params via get_params() — immutable dict, safe to call anytime.
"""

from __future__ import annotations

import json
import logging
import math
from copy import deepcopy
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from config import ADAPTIVE_STATE_PATH

logger = logging.getLogger(__name__)


# ─── Parameter bounds ─────────────────────────────────────────────────────────

BOUNDS: dict[str, tuple[float, float]] = {
    "long_threshold":  (55.0, 70.0),   # Fuzzy score threshold to open LONG
    "short_threshold": (30.0, 45.0),   # Fuzzy score threshold to open SHORT (low = more bearish)
    "min_confidence":  (0.35, 0.60),   # Min fuzzy confidence to take a signal
    "cluster_min":     (0.15, 0.40),   # Min absolute cluster score
}

# Default (starting) values — must be within BOUNDS
DEFAULT_PARAMS: dict[str, float] = {
    "long_threshold":  62.0,
    "short_threshold": 38.0,
    "min_confidence":  0.45,
    "cluster_min":     0.25,
}


# ─── Adaptive state ───────────────────────────────────────────────────────────

@dataclass
class AdaptiveState:
    params: dict[str, float] = field(default_factory=lambda: deepcopy(DEFAULT_PARAMS))
    baseline_params: dict[str, float] = field(default_factory=lambda: deepcopy(DEFAULT_PARAMS))

    total_trades:         int   = 0
    baseline_win_rate:    float = 0.0
    baseline_profit_factor: float = 0.0

    # Post-update tracking for auto-revert
    trades_since_update:   int   = 0
    wins_since_update:     int   = 0
    gross_profit_since:    float = 0.0
    gross_loss_since:      float = 0.0

    # Decay state
    learning_rate: float = 0.02       # decreases over time

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AdaptiveState":
        return cls(**data)


# ─── Engine ───────────────────────────────────────────────────────────────────

class AdaptiveEngine:
    """
    Gradual parameter adaptation based on live performance.

    Core loop (called by main.py after each closed trade):
        adaptive.on_trade_closed(pnl, direction, fuzzy_score, cluster_score)

    When MIN_TRADES reached:
        1. Compute baseline metrics on first update
        2. Adjust params by LEARNING_RATE × gradient
        3. Clamp to BOUNDS
        4. Monitor REVERT_IF_WORSE trades; auto-revert if metrics worse
    """

    MIN_TRADES:    int   = 100
    LEARNING_RATE: float = 0.02
    LEARNING_DECAY: float = 0.995
    REVERT_IF_WORSE: int = 30

    def __init__(self, state_path: str = ADAPTIVE_STATE_PATH):
        self.state_path = Path(state_path)
        self.state      = self._load_or_init()
        logger.info("AdaptiveEngine loaded — trades=%d params=%s",
                    self.state.total_trades, self.state.params)

    # ── Public API ────────────────────────────────────────────────────────────

    def get_params(self) -> dict[str, float]:
        """Return current adaptive parameters (safe to call from main loop)."""
        return dict(self.state.params)

    def on_trade_closed(
        self,
        pnl: float,
        fuzzy_score: float,
        cluster_score: float,
        direction: str,
    ) -> None:
        """
        Update state on each trade close. Triggers adaptation when MIN_TRADES met.
        Automatically saves state to disk after every adaptation.
        """
        self.state.total_trades += 1
        self.state.trades_since_update += 1

        if pnl > 0:
            self.state.wins_since_update += 1
            self.state.gross_profit_since += pnl
        else:
            self.state.gross_loss_since += abs(pnl)

        # Only adapt after MIN_TRADES
        if self.state.total_trades < self.MIN_TRADES:
            return

        # First time reaching MIN_TRADES: set baseline
        if self.state.baseline_win_rate == 0.0:
            self._set_baseline()
            return

        # Auto-revert check every REVERT_IF_WORSE trades
        if self.state.trades_since_update >= self.REVERT_IF_WORSE:
            if self._should_revert():
                self._revert_to_baseline()
            else:
                self._adapt(fuzzy_score, cluster_score, pnl, direction)
            self._reset_tracking()
            self._save()

    def reset(self) -> None:
        """Reset to defaults (use after major market regime change or data gap)."""
        self.state = AdaptiveState()
        self._save()
        logger.info("AdaptiveEngine reset to defaults")

    # ── Adaptation logic ─────────────────────────────────────────────────────

    def _set_baseline(self) -> None:
        """Capture baseline metrics from accumulated trades_since_update data."""
        n = self.state.trades_since_update
        if n == 0:
            return
        self.state.baseline_win_rate = self.state.wins_since_update / n
        self.state.baseline_profit_factor = (
            self.state.gross_profit_since / self.state.gross_loss_since
            if self.state.gross_loss_since > 0 else 1.0
        )
        self.state.baseline_params = dict(self.state.params)
        self._reset_tracking()
        logger.info(
            "Baseline set: WR=%.1f%% PF=%.2f",
            self.state.baseline_win_rate * 100,
            self.state.baseline_profit_factor,
        )

    def _adapt(
        self,
        fuzzy_score: float,
        cluster_score: float,
        pnl: float,
        direction: str,
    ) -> None:
        """
        Gradient-like adaptation:
        - Winning trades with borderline scores → relax thresholds slightly
        - Losing trades with high-confidence scores → tighten thresholds slightly
        """
        lr = self.state.learning_rate

        # Compute current window win rate
        n = self.state.trades_since_update
        wr = self.state.wins_since_update / n if n > 0 else 0.5

        params = dict(self.state.params)

        if wr > self.state.baseline_win_rate:
            # Performing better → relax slightly (trade more)
            delta = lr * 0.5
            params["long_threshold"]  = params["long_threshold"]  - delta * 10
            params["short_threshold"] = params["short_threshold"] + delta * 10
            params["min_confidence"]  = params["min_confidence"]  - delta
            params["cluster_min"]     = params["cluster_min"]     - delta
        else:
            # Performing worse → tighten (trade less, higher quality only)
            delta = lr * 0.5
            params["long_threshold"]  = params["long_threshold"]  + delta * 10
            params["short_threshold"] = params["short_threshold"] - delta * 10
            params["min_confidence"]  = params["min_confidence"]  + delta
            params["cluster_min"]     = params["cluster_min"]     + delta

        # Clamp within bounds
        for key, (lo, hi) in BOUNDS.items():
            params[key] = max(lo, min(hi, params[key]))

        self.state.params = params

        # Decay learning rate
        self.state.learning_rate = max(
            0.001,   # floor: never go below 0.1%
            self.state.learning_rate * self.LEARNING_DECAY,
        )

        logger.info(
            "Adaptive update: WR=%.1f%% (baseline=%.1f%%) lr=%.4f new_params=%s",
            wr * 100, self.state.baseline_win_rate * 100,
            self.state.learning_rate, params,
        )

    def _should_revert(self) -> bool:
        """Return True if current window performance is worse than baseline."""
        n = self.state.trades_since_update
        if n == 0:
            return False

        curr_wr = self.state.wins_since_update / n
        curr_pf = (
            self.state.gross_profit_since / self.state.gross_loss_since
            if self.state.gross_loss_since > 0 else 1.0
        )

        # Both WR AND PF must be lower to trigger revert
        wr_worse = curr_wr < self.state.baseline_win_rate * 0.90   # >10% worse
        pf_worse = curr_pf < self.state.baseline_profit_factor * 0.80  # >20% worse

        return wr_worse and pf_worse

    def _revert_to_baseline(self) -> None:
        self.state.params = dict(self.state.baseline_params)
        logger.warning(
            "AdaptiveEngine: performance degraded — reverted to baseline params %s",
            self.state.baseline_params,
        )

    def _reset_tracking(self) -> None:
        self.state.trades_since_update  = 0
        self.state.wins_since_update    = 0
        self.state.gross_profit_since   = 0.0
        self.state.gross_loss_since     = 0.0

    # ── Persistence ──────────────────────────────────────────────────────────

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump(self.state.to_dict(), f, indent=2, default=str)
        except OSError as exc:
            logger.error("AdaptiveEngine save failed: %s", exc)

    def _load_or_init(self) -> AdaptiveState:
        if self.state_path.exists():
            try:
                with open(self.state_path, encoding="utf-8") as f:
                    data = json.load(f)
                return AdaptiveState.from_dict(data)
            except (json.JSONDecodeError, TypeError, KeyError) as exc:
                logger.warning(
                    "AdaptiveEngine state corrupt (%s) — starting fresh", exc
                )
        return AdaptiveState()

    def clamp(self, key: str, value: float) -> float:
        """Utility: clamp a value to the bounds of a given param key."""
        lo, hi = BOUNDS[key]
        return max(lo, min(hi, value))

    @property
    def is_active(self) -> bool:
        return self.state.total_trades >= self.MIN_TRADES
