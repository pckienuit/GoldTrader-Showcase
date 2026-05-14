import pandas as pd
from typing import Optional
from loguru import logger
from strategies.base_strategy import BaseStrategy, Signal
from core.config_manager import config
import MetaTrader5 as mt5


class GridTrading(BaseStrategy):
    def __init__(self):
        super().__init__("Grid Trading", config.strategies.grid_trading.model_dump())
        self.require_sideway = self.config['require_sideway']
        self.grid_spacing_atr = self.config['grid_spacing_atr']
        self.tp_mult = self.config['take_profit_atr']
        self.max_levels = self.config['max_grid_levels']
        # Guard: prevent re-setup while an active grid exists.
        # Reset only when all positions with our magic are closed.
        self._grid_center: float | None = None
        self._grid_spacing: float | None = None

    def should_activate(self, market_classification: dict) -> bool:
        """Activate strictly ONLY when market classification confirms sideway."""
        if not self.is_enabled:
            return False
        is_side = market_classification.get('is_sideway', False)
        if self.require_sideway and not is_side:
            return False
        return True

    def analyze(self, df: pd.DataFrame, market_classification: dict) -> Optional[Signal]:
        """
        Grid trading emits a GRID_SETUP signal.
        """
        if len(df) < 5:
            return None

        current = df.iloc[-1]
        close = current['close']
        atr = current['atr_14']

        spacing_points = self.calculate_atr_distance(atr, self.grid_spacing_atr)
        tp_points = self.calculate_atr_distance(atr, self.tp_mult)

        # ── Throttle: skip if price hasn't moved enough from last center ──
        # Prevents duplicate triggers on the same price level.
        if self._grid_center is not None:
            price_moved = abs(close - self._grid_center) / spacing_points
            if price_moved < 0.5:
                return None

        self._grid_center = close
        self._grid_spacing = spacing_points

        logger.info(f"{self.name} conditions met. Triggering Grid Setup at {close} +/- {spacing_points:.2f}")

        return Signal(
            action="GRID_SETUP",
            price=close,
            sl_points=spacing_points * self.max_levels,
            tp_points=tp_points,
            strategy_name=self.name,
            confidence=0.9
        )
