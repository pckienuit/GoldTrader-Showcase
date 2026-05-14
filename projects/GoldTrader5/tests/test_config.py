"""
Tests for config.py.
Validates that all thresholds are within sane ranges.
"""

import pytest
import config


class TestRiskConfig:
    def test_risk_normal_between_0_and_5pct(self):
        assert 0 < config.RISK_NORMAL_PCT <= 0.05

    def test_risk_strong_greater_than_normal(self):
        assert config.RISK_STRONG_CLUSTER_PCT > config.RISK_NORMAL_PCT

    def test_risk_post_losses_less_than_normal(self):
        assert config.RISK_POST_LOSSES_PCT < config.RISK_NORMAL_PCT

    def test_risk_high_dd_less_than_post_losses(self):
        assert config.RISK_HIGH_DD_PCT < config.RISK_POST_LOSSES_PCT

    def test_consecutive_loss_threshold_positive(self):
        assert config.CONSECUTIVE_LOSS_THRESHOLD > 0


class TestCircuitBreakers:
    def test_daily_loss_limit_reasonable(self):
        assert 0 < config.DAILY_LOSS_LIMIT_PCT <= 0.10

    def test_dd_emergency_greater_than_daily(self):
        assert config.DD_EMERGENCY_PCT > config.DAILY_LOSS_LIMIT_PCT

    def test_dd_high_between_daily_and_emergency(self):
        assert config.DAILY_LOSS_LIMIT_PCT < config.DD_HIGH_PCT < config.DD_EMERGENCY_PCT

    def test_consecutive_loss_state_trigger_positive(self):
        assert config.CONSECUTIVE_LOSS_STATE_TRIGGER > 0

    def test_cooldown_at_least_one_hour(self):
        assert config.CONSECUTIVE_LOSS_COOLDOWN_S >= 3600


class TestTrailingConfig:
    def test_trail_triggers_ascending(self):
        assert config.TRAIL_BE_ATR < config.TRAIL_S1_ATR < config.TRAIL_S2_ATR

    def test_trail_s2_closer_than_s1(self):
        assert config.TRAIL_S2_DIST_ATR < config.TRAIL_S1_DIST_ATR

    def test_min_trail_step_positive(self):
        assert config.MIN_TRAIL_STEP_POINTS > 0


class TestDecisionThresholds:
    def test_fuzzy_confidence_range(self):
        assert 0 < config.MIN_FUZZY_CONFIDENCE < 1.0

    def test_cluster_score_range(self):
        assert 0 < config.MIN_CLUSTER_SCORE < 1.0


class TestKPI:
    def test_profit_factor_above_1(self):
        assert config.KPI_MIN_PROFIT_FACTOR > 1.0

    def test_win_rate_above_breakeven_for_rr(self):
        # For R:R = 2x, breakeven WR = 33%. Target > 30% is sane minimum.
        assert config.KPI_MIN_WIN_RATE > 0.30

    def test_max_dd_below_20pct(self):
        assert config.KPI_MAX_DRAWDOWN < 0.20

    def test_trades_week_range_valid(self):
        assert config.KPI_MIN_TRADES_WEEK < config.KPI_MAX_TRADES_WEEK


class TestSpreadConfig:
    def test_spread_multiplier_above_1(self):
        assert config.SPREAD_VETO_MULTIPLIER > 1.0

    def test_all_sessions_have_fallback(self):
        required = {"ASIA", "EUROPE", "OVERLAP", "US"}
        assert required == set(config.SPREAD_SESSION_FALLBACKS.keys())

    def test_fallback_spreads_positive(self):
        for session, val in config.SPREAD_SESSION_FALLBACKS.items():
            assert val > 0, f"Fallback spread for {session} is not positive"


class TestAdaptiveBounds:
    def test_all_bounds_defined(self):
        expected = {"long_threshold", "short_threshold", "min_confidence", "cluster_min"}
        assert expected == set(config.ADAPTIVE_BOUNDS.keys())

    def test_bounds_are_valid_ranges(self):
        for key, (lo, hi) in config.ADAPTIVE_BOUNDS.items():
            assert lo < hi, f"Bound {key}: lo={lo} >= hi={hi}"

    def test_long_threshold_above_50(self):
        lo, hi = config.ADAPTIVE_BOUNDS["long_threshold"]
        assert lo >= 50

    def test_short_threshold_below_50(self):
        lo, hi = config.ADAPTIVE_BOUNDS["short_threshold"]
        assert hi <= 50


class TestBacktestConfig:
    def test_is_ratio_valid(self):
        assert 0 < config.BT_IS_RATIO < 1.0

    def test_windows_at_least_3(self):
        assert config.BT_WINDOWS >= 3

    def test_min_oos_trades_sufficient(self):
        assert config.BT_MIN_OOS_TRADES >= 50


class TestNewsConfig:
    def test_news_block_minutes_positive(self):
        assert config.NEWS_BLOCK_MINUTES > 0

    def test_news_symbols_include_usd(self):
        assert "USD" in config.NEWS_SYMBOLS


class TestTimingConfig:
    def test_loop_sleep_reasonable(self):
        assert 0 < config.LOOP_SLEEP_S <= 2.0

    def test_trailing_interval_positive(self):
        assert config.TRAILING_INTERVAL_S > 0

    def test_http_timeout_positive(self):
        assert config.HTTP_TIMEOUT_S > 0
