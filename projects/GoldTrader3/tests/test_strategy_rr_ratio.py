import pytest
import pandas as pd
from unittest.mock import MagicMock, patch
from strategies.range_fade import RangeFade
from strategies.hf_scalping import HFScalping

def test_range_fade_skips_when_rr_below_minimum():
    with patch("strategies.range_fade.config") as mock_conf:
        mock_conf.strategies.range_fade.session_filter = []
        mock_conf.sl_tp.atr_sl_multiplier = 1.5
        mock_conf.sl_tp.atr_tp_multiplier = 2.0
        mock_conf.sl_tp.min_rr_ratio = 1.0
        
        strategy = RangeFade()
        strategy.is_enabled = True
        
        df = pd.DataFrame([{
            "open": 2000.0,
            "high": 2010.0,
            "low": 1990.0,
            "close": 1995.0, # hit lower bb
            "atr_14": 10.0, # 1 ATR = 10
            "rsi_14": 40.0,
            "vwap": 1998.0, # distance to vwap is 3.0
            "bb_upper": 2010.0,
            "bb_lower": 1995.0
        }] * 20)
        
        # Make previous candle meet conditions
        df.loc[18, "rsi_14"] = 40.0
        
        # Expected behavior:
        # SL = 1.5 * 10 = 15.0
        # TP = max(3.0, 0.5*10) = 5.0
        # RR = 5 / 15 = 0.33, which is < 1.0 (min_rr_ratio)
        
        signal = strategy.analyze(df, {})
        assert signal is None # Skipped due to low Risk-Reward ratio

def test_hf_scalping_rr_stable_volatile():
    with patch("strategies.hf_scalping.config") as mock_conf:
        strategy = HFScalping()
        strategy.is_enabled = True
        strategy.min_atr_pct = 0.05
        strategy.sl_multiplier = 1.2
        strategy.tp_multiplier = 1.8
        
        df = pd.DataFrame([{
            "open": 1990.0,
            "high": 2010.0,
            "low": 1990.0,
            "close": 2005.0,
            "atr_14": 10.0,
            "atr_ratio": 0.1,
            "ema_14": 2000.0,
            "ema_28": 1995.0
        }] * 5)
        
        # Make previous candle dip below ema_14
        df.loc[3, "low"] = 1999.0
        
        classification = {"market_state": "volatile", "ensemble_bias": "ranging"}
        signal = strategy.analyze(df, classification)
        
        # Volatile modifies SL by 1.3 -> mod_sl = 1.2 * 1.3 = 1.56
        # Target TP should be scaled to keep original R:R of (1.8 / 1.2) = 1.5
        # So TP = 1.56 * 1.5 = 2.34 ATR
        # In points (ATR=10): SL = 15.6, TP = 23.4
        
        assert signal is not None
        assert abs(signal.sl_points - 15.6) < 0.01
        assert abs(signal.tp_points - 23.4) < 0.01
