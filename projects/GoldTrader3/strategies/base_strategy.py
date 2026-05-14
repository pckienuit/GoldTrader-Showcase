from abc import ABC, abstractmethod
import pandas as pd
from typing import Optional, Dict

class Signal:
    def __init__(self, action: str, price: float, sl_points: float, tp_points: float, 
                 strategy_name: str, confidence: float = 1.0, expiration_bars: int = 0):
        self.action = action  # "BUY" or "SELL" or "CLOSE"
        self.price = price
        self.sl_points = sl_points
        self.tp_points = tp_points
        self.strategy_name = strategy_name
        self.confidence = confidence
        self.expiration_bars = expiration_bars

    def __repr__(self):
        return f"Signal({self.action} @ {self.price:.2f}, SL:{self.sl_points:.2f}, TP:{self.tp_points:.2f}, [{self.strategy_name}])"

class BaseStrategy(ABC):
    def __init__(self, name: str, config: dict):
        self.name = name
        self.config = config
        self.is_enabled = config.get("enabled", False)

    @abstractmethod
    def should_activate(self, market_classification: dict) -> bool:
        """Condition to allow the strategy to generate signals."""
        pass

    @abstractmethod
    def analyze(self, df: pd.DataFrame, market_classification: dict) -> Optional[Signal]:
        """Analyze the latest data and return a Signal if entry criteria met."""
        pass

    def calculate_atr_distance(self, atr: float, multiplier: float) -> float:
        """Utility to convert ATR multiplier to points based strictly on ratio config."""
        return atr * multiplier
