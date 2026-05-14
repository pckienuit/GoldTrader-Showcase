import pytest
from analysis.fuzzy_engine import FuzzyEngine
from loguru import logger

@pytest.fixture
def engine():
    return FuzzyEngine()

def test_fuzzy_initialization(engine):
    # Simply test if object constructed successfully
    assert engine is not None
    assert engine.system is not None

def test_evaluate_ranging(engine):
    # Ranging: Low ATR ratio, neutral trend strength, neutral RSI
    atr_ratio = 0.001
    trend_str = 0.0
    rsi = 50
    
    state, conf = engine.evaluate(atr_ratio, trend_str, rsi)
    
    assert state == "ranging"
    
def test_evaluate_strong_trend(engine):
    # Strong Trend: High ATR ratio, strong uptrend, overbought RSI
    atr_ratio = 0.01
    trend_str = 0.8
    rsi = 85
    
    state, conf = engine.evaluate(atr_ratio, trend_str, rsi)
    
    # Must be classified as a strong trend
    assert state == "strong_trend"
    
def test_evaluate_volatile(engine):
    # Volatile: High ATR ratio, neutral trend 
    # Usually meaning big price swings in a range
    atr_ratio = 0.012
    trend_str = 0.0
    rsi = 50
    
    state, conf = engine.evaluate(atr_ratio, trend_str, rsi)
    
    assert state == "volatile"

def test_evaluate_weak_trend(engine):
    # Weak trend: Low volatility but steady direction
    atr_ratio = 0.001
    trend_str = 0.4 # Uptrend but not massive
    rsi = 60
    
    state, conf = engine.evaluate(atr_ratio, trend_str, rsi)
    
    assert state == "weak_trend"
