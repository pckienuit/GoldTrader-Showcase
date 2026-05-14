"""
Candlestick pattern helpers.
"""

def detect_bearish_engulfing(row, prev_row):
    """Check Bearish Engulfing pattern using two rows."""
    is_prev_bullish = prev_row["close"] > prev_row["open"]
    is_curr_bearish = row["close"] < row["open"]
    engulfing = (row["open"] >= prev_row["close"]) and (row["close"] < prev_row["open"])
    return is_prev_bullish and is_curr_bearish and engulfing


def detect_bullish_engulfing(row, prev_row):
    """Check Bullish Engulfing pattern using two rows."""
    is_prev_bearish = prev_row["close"] < prev_row["open"]
    is_curr_bullish = row["close"] > row["open"]
    engulfing = (row["open"] <= prev_row["close"]) and (row["close"] > prev_row["open"])
    return is_prev_bearish and is_curr_bullish and engulfing
