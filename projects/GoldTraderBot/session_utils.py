"""
Session and timezone helpers for VN (UTC+7) session logic.
"""

from config import (
    PEAK_HOURS_START, PEAK_HOURS_END,
    ASIAN_SESSION_START, ASIAN_SESSION_END, USE_ASIAN_SESSION_FILTER,
    BLACKOUT_START, BLACKOUT_END, USE_BLACKOUT_FILTER,
)

# MT5 Timezone offset (Exness thường là UTC+0 hoặc UTC+2/+3)
MT5_TIMEZONE_OFFSET = 0
VN_TIMEZONE_OFFSET = 7


def get_vn_hour(candle_time):
    """
    Convert MT5 time to VN hour.
    MT5 time (UTC+0) → VN time (UTC+7)
    """
    return (candle_time.hour - MT5_TIMEZONE_OFFSET + VN_TIMEZONE_OFFSET) % 24


def is_peak_session(candle_time):
    """
    Check if candle time is in peak session (VN time).
    Default: 14:00 - 23:00 VN.
    """
    vn_hour = get_vn_hour(candle_time)
    if PEAK_HOURS_START <= PEAK_HOURS_END:
        return PEAK_HOURS_START <= vn_hour < PEAK_HOURS_END
    return vn_hour >= PEAK_HOURS_START or vn_hour < PEAK_HOURS_END


def is_asian_session(candle_time):
    """
    Check if candle time is in Asian scalping session (VN time).
    """
    if not USE_ASIAN_SESSION_FILTER:
        return True

    vn_hour = get_vn_hour(candle_time)
    if ASIAN_SESSION_START <= ASIAN_SESSION_END:
        return ASIAN_SESSION_START <= vn_hour < ASIAN_SESSION_END
    return vn_hour >= ASIAN_SESSION_START or vn_hour < ASIAN_SESSION_END


def is_blackout_period(candle_time):
    """
    Check if candle time is in blackout period (VN time).
    """
    if not USE_BLACKOUT_FILTER:
        return False

    vn_hour = get_vn_hour(candle_time)
    return BLACKOUT_START <= vn_hour < BLACKOUT_END
