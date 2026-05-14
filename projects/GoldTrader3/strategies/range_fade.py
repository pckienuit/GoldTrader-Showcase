import pandas as pd
from typing import Optional
from loguru import logger
from datetime import datetime, timezone
from strategies.base_strategy import BaseStrategy, Signal
from core.config_manager import config

# Session hour ranges in UTC
_SESSION_HOURS: dict[str, tuple[int, int]] = {
    "ASIA":     (0, 8),
    "EARLY_EU": (7, 10),
    "EU":       (8, 17),
    "US":       (13, 22),
}

class RangeFade(BaseStrategy):
    def __init__(self):
        super().__init__("Range Fade", config.strategies.range_fade.model_dump())
        self.allowed_sessions = self.config['session_filter']
        self.sl_buffer_atr = config.sl_tp.atr_sl_multiplier # using standard SL/TP rules
        self.tp_mult = config.sl_tp.atr_tp_multiplier

    def _is_allowed_session(self) -> bool:
        """Return True only when current UTC time falls within an allowed session."""
        if not self.allowed_sessions:
            return True  # No filter configured — allow all sessions

        current_hour = datetime.now(timezone.utc).hour
        for session in self.allowed_sessions:
            session_range = _SESSION_HOURS.get(session)
            if session_range and session_range[0] <= current_hour < session_range[1]:
                return True

        logger.debug(f"RangeFade: outside allowed sessions {self.allowed_sessions} (UTC hour={current_hour}). Skipping.")
        return False

    def should_activate(self, market_classification: dict) -> bool:
        if not self.is_enabled:
            return False

        # Session filter — avoid London Open / US Open spike risk
        if not self._is_allowed_session():
            return False

        ms = market_classification.get('market_state')
        ensemble = market_classification.get('ensemble_bias')

        # Ranges or weak volatile sideways
        if ms in ["ranging", "weak_trend"]:
            if ensemble in ["ranging", "calm"]:
                return True

        return False

    def analyze(self, df: pd.DataFrame, market_classification: dict) -> Optional[Signal]:
        if len(df) < 20:
            return None

        current = df.iloc[-1]
        previous = df.iloc[-2]
        
        close = current['close']
        atr = current['atr_14']
        rsi = current['rsi_14']
        vwap = current['vwap']
        bb_upper = current['bb_upper']
        bb_lower = current['bb_lower']
        
        action = None
        
        # Mean Reversion at Bollinger Bands Boundaries (Flexible zone approach)
        # Buy: price hits lower BB, RSI is relatively low, closed bullishly or near the band
        if current['low'] <= bb_lower + (atr * 0.2) and close < vwap:
            if previous['rsi_14'] < 45 and current['close'] >= current['open']:
                action = "BUY"
                
        # Sell: price hits upper BB, RSI is relatively high, closed bearishly or near the band
        elif current['high'] >= bb_upper - (atr * 0.2) and close > vwap:
            if previous['rsi_14'] > 55 and current['close'] <= current['open']:
                action = "SELL"
                
        if action:
            # TP targeted near VWAP (or ratio based)
            tp_dist = abs(vwap - close)
            # Minimum TP
            min_tp_dist = self.calculate_atr_distance(atr, 0.5)
            tp_dist = max(tp_dist, min_tp_dist)
            
            # SL outside BB band + 0.5 ATR buffer
            sl_dist = self.calculate_atr_distance(atr, self.sl_buffer_atr)
            
            # Minimum RR guard check
            min_rr = getattr(config.sl_tp, "min_rr_ratio", 1.0)
            if tp_dist < sl_dist * min_rr:
                logger.debug(f"{self.name}: R:R too low ({tp_dist:.2f}/{sl_dist:.2f}). Skipping.")
                return None
            
            logger.info(f"{self.name} signal triggered: {action} at {close} (Target VWAP/Mean)")
            return Signal(
                action=action,
                price=close,
                sl_points=sl_dist,
                tp_points=tp_dist,
                strategy_name=self.name,
                confidence=0.75
            )

        return None
