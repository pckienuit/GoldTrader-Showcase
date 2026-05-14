import pandas as pd
from typing import Optional
from loguru import logger
from strategies.base_strategy import BaseStrategy, Signal
from core.config_manager import config

class HFScalping(BaseStrategy):
    def __init__(self):
        super().__init__("HF Scalping", config.strategies.hf_scalping.model_dump())
        self.min_atr_pct = self.config['min_atr_filter_pct']
        self.sl_multiplier = self.config['sl_atr_multiplier']
        self.tp_multiplier = self.config['tp_atr_multiplier']

    def should_activate(self, market_classification: dict) -> bool:
        if not self.is_enabled:
            return False
            
        ms = market_classification.get('market_state')
        ensemble = market_classification.get('ensemble_bias')
        
        # Avoid scalping in dead calm or absolute storm
        if ms == "ranging" or ensemble == "storm":
            return False
            
        # Scalp on volatile transitions or weak trends
        return True

    def analyze(self, df: pd.DataFrame, market_classification: dict) -> Optional[Signal]:
        if len(df) < 5:
            return None

        current = df.iloc[-1]
        previous = df.iloc[-2]
        
        atr = current['atr_14']
        atr_ratio_pct = current['atr_ratio'] * 100 # Convert to %
        
        # Dead market filter
        if atr_ratio_pct < self.min_atr_pct:
            return None
        
        ema_14 = current['ema_14']
        ema_28 = current['ema_28']
        
        action = None
        
        # Pullback trend-following scalping (avoiding rigid 1-bar strict crosses)
        # Trend is up, price dipped to short EMA, and now formed a bullish candle above it
        if ema_14 > ema_28:
            dipped = previous['low'] < ema_14 or current['low'] < ema_14
            bullish_close = current['close'] > current['open'] and current['close'] > ema_14
            if dipped and bullish_close:
                action = "BUY"
                
        # Trend is down, price rallied to short EMA, and now formed a bearish candle below it
        elif ema_14 < ema_28:
            rallied = previous['high'] > ema_14 or current['high'] > ema_14
            bearish_close = current['close'] < current['open'] and current['close'] < ema_14
            if rallied and bearish_close:
                action = "SELL"
                
        if action:
            # Dynamic SL tightening based on volatility classification
            ms = market_classification.get("market_state")
            mod_sl = self.sl_multiplier
            if ms == "volatile":
                mod_sl *= 1.3
            elif ms == "weak_trend":
                mod_sl *= 0.8
                
            sl_dist = self.calculate_atr_distance(atr, mod_sl)
            rr_target = self.tp_multiplier / self.sl_multiplier
            tp_dist = sl_dist * rr_target
            
            logger.debug(f"{self.name} generated {action} at {current['close']} (ModSL x{mod_sl:.2f})")
            return Signal(
                action=action,
                price=current['close'],
                sl_points=sl_dist,
                tp_points=tp_dist,
                strategy_name=self.name,
                confidence=0.8
            )

        return None
