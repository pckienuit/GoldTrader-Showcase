import pandas as pd
from loguru import logger
from analysis.fuzzy_engine import FuzzyEngine
from typing import TYPE_CHECKING
import numpy as np

if TYPE_CHECKING:
    from learning.fuzzy_learner import FuzzyLearner

class MarketClassifier:
    def __init__(self, learner: "FuzzyLearner | None" = None):
        self.fuzzy_engine = FuzzyEngine()
        # Optional learner to scale confidence by learned weights.
        # Set after FuzzyLearner is instantiated to avoid circular import.
        self.learner = learner

    def _normalize_trend_strength(self, df: pd.DataFrame) -> float:
        """
        Normalize EMA slope to generic [-1, 1] range.
        If EMA_9 >> EMA_50, trend_strength approach 1.
        If EMA_9 << EMA_50, trend_strength approach -1.
        """
        try:
            current_ema9 = df['ema_9'].iloc[-1]
            current_ema50 = df['ema_50'].iloc[-1]
            
            # Distance as percentage of price
            close_price = df['close'].iloc[-1]
            diff_pct = (current_ema9 - current_ema50) / close_price
            
            # Typical difference might be 0.5% (0.005)
            # Use tanh to squash into [-1, 1]
            strength = np.tanh(diff_pct * 200) # Tuning factor
            return strength
        except Exception:
            return 0.0

    def evaluate_ensemble_atr(self, df: pd.DataFrame) -> str:
        """
        Evaluates the relationship between fast, slow, and trend ATRs.
        Returns the volatility bias: 'breakout', 'ranging', 'calm', or 'storm'
        """
        try:
            atr_7 = df['atr_7'].iloc[-1]
            atr_21 = df['atr_21'].iloc[-1]
            atr_50 = df['atr_50'].iloc[-1]
            close = df['close'].iloc[-1]
            
            atr_7_pct = atr_7 / close
            atr_21_pct = atr_21 / close
            
            # Logic from requirements
            # If ATR_fast >> ATR_slow -> breakout
            if atr_7 > atr_21 * 1.5:
                # Rapid expansion
                return "breakout"
            
            # If ATR_fast << ATR_slow -> ranging/coiling
            if atr_7 < atr_21 * 0.7:
                return "ranging"
                
            # Absolute thresholds (could be parameterized)
            # Both very low -> calm (Grid eligible)
            if atr_7_pct < 0.0015 and atr_21_pct < 0.0015:
                return "calm"
                
            # Both very high -> storm (Only Dual Momentum)
            if atr_7_pct > 0.005 and atr_21_pct > 0.005:
                return "storm"
                
            return "normal"
            
        except Exception as e:
            logger.error(f"Ensemble ATR evaluate error: {e}")
            return "normal"

    def classify(self, df: pd.DataFrame) -> dict:
        """
        Main entry point to determine market regime.
        Analyzes the latest row in the indicator dataframe.
        """
        try:
            current_atr_ratio = df['atr_ratio'].iloc[-1]
            current_rsi = df['rsi_14'].iloc[-1]
            current_trend_strength = self._normalize_trend_strength(df)
            
            # 1. Fuzzy Classification
            fuzzy_state, fuzzy_conf = self.fuzzy_engine.evaluate(
                current_atr_ratio=current_atr_ratio,
                current_trend_strength=current_trend_strength,
                current_rsi=current_rsi
            )

            # Apply learned confidence scaling if a learner is attached.
            # This is the injection point that makes self-learning actually affect decisions.
            if self.learner is not None:
                fuzzy_conf = self.learner.scale_confidence(fuzzy_state, fuzzy_conf)

            # 2. Ensemble ATR analysis
            ensemble_bias = self.evaluate_ensemble_atr(df)
            
            # Combine logic. For grid trading, we STRICTLY NEED "ranging" or "calm"
            is_sideway = False
            # Relaxed sideway detection to prevent overfitting to strictly perfect narrow ranges
            if ensemble_bias == "calm":
                is_sideway = True
            elif fuzzy_state == "ranging" and ensemble_bias in ["ranging", "calm", "normal"]:
                is_sideway = True
            elif fuzzy_state == "weak_trend" and ensemble_bias in ["ranging", "calm"]:
                is_sideway = True
                
            classification = {
                "market_state": fuzzy_state,
                "fuzzy_confidence": round(fuzzy_conf, 2),
                "ensemble_bias": ensemble_bias,
                "is_sideway": is_sideway,     # Critical for Grid Trading cap
                "atr_ratio": round(current_atr_ratio, 5),
                "trend_strength": round(current_trend_strength, 2)
            }
            
            logger.debug(f"Market Classified: {classification}")
            return classification
            
        except Exception as e:
            logger.error(f"Market classification failed: {e}")
            # Failsafe return
            return {
                "market_state": "volatile",
                "fuzzy_confidence": 0.0,
                "ensemble_bias": "normal",
                "is_sideway": False,
                "atr_ratio": 0.0,
                "trend_strength": 0.0
            }
