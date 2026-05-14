import pandas as pd
from typing import Optional
from loguru import logger
from strategies.base_strategy import BaseStrategy, Signal
from core.config_manager import config

class DualMomentum(BaseStrategy):
    def __init__(self):
        super().__init__("Dual Momentum", config.strategies.dual_momentum.model_dump())
        self.pullback_atr_dist = self.config['pullback_ema_distance_atr']
        self.rsi_ob = self.config['rsi_overbought_pct']
        self.rsi_os = self.config['rsi_oversold_pct']
        self.sl_multiplier = config.sl_tp.atr_sl_multiplier
        self.tp_multiplier = config.sl_tp.atr_tp_multiplier

    def should_activate(self, market_classification: dict) -> bool:
        """Activate only in trending markets or high confidence volatile transitions."""
        if not self.is_enabled:
            return False
            
        ms = market_classification.get('market_state')
        conf = market_classification.get('fuzzy_confidence', 0)
        
        if ms in ["strong_trend", "weak_trend"]:
            return True
        if ms == "volatile" and conf > 0.6:
            # Allows trading breakouts during high volatility
            return True
        return False

    def analyze(self, df: pd.DataFrame, market_classification: dict) -> Optional[Signal]:
        if len(df) < 2:
            return None

        current = df.iloc[-1]
        previous = df.iloc[-2]
        
        ema_fast = current['ema_9']
        ema_slow = current['ema_50']
        
        close = current['close']
        atr = current['atr_14']
        rsi = current['rsi_14']
        stoch_k = current['stoch_k']
        stoch_d = current['stoch_d']
        
        # Trend detection
        is_bullish = ema_fast > ema_slow
        is_bearish = ema_fast < ema_slow
        
        # Stoch crossover confirmed this bar or previous
        stoch_cross_up = (previous['stoch_k'] <= previous['stoch_d']) and (stoch_k > stoch_d)
        stoch_cross_down = (previous['stoch_k'] >= previous['stoch_d']) and (stoch_k < stoch_d)
        
        action = None
        
        # Bullish Pullback: low dipped near/below EMA9, then stoch crosses up
        if is_bullish:
            dipped_near_ema = current['low'] <= (ema_fast + atr * self.pullback_atr_dist)
            if dipped_near_ema and rsi > self.rsi_os:
                if stoch_cross_up and stoch_d < 50: # Relaxed from 40 to 50
                    action = "BUY"
                    
        # Bearish Pullback: high spiked near/above EMA9, then stoch crosses down
        elif is_bearish:
            spiked_near_ema = current['high'] >= (ema_fast - atr * self.pullback_atr_dist)
            if spiked_near_ema and rsi < self.rsi_ob:
                if stoch_cross_down and stoch_d > 50: # Relaxed from 60 to 50
                    action = "SELL"
        
        if action:
            sl_dist = self.calculate_atr_distance(atr, self.sl_multiplier)
            tp_dist = self.calculate_atr_distance(atr, self.tp_multiplier)
            
            logger.info(f"{self.name} signal triggered: {action} at {close}")
            return Signal(
                action=action, 
                price=close, 
                sl_points=sl_dist, 
                tp_points=tp_dist, 
                strategy_name=self.name,
                confidence=market_classification.get("fuzzy_confidence", 1.0)
            )
            
        return None
