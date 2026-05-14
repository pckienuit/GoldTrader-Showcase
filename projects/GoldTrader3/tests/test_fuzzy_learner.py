import pytest
import yaml
from unittest.mock import MagicMock, patch
from learning.fuzzy_learner import FuzzyLearner, _ALL_STRATEGY_NAMES


@pytest.fixture
def temp_rules_file(tmp_path):
    return tmp_path / "fuzzy_rules.yaml"


@pytest.fixture
def mock_tracker():
    return MagicMock()


@pytest.fixture
def learner(mock_tracker, temp_rules_file):
    return FuzzyLearner(mock_tracker, rules_path=str(temp_rules_file))


# ------------------------------------------------------------------ #
# Weight persistence                                                   #
# ------------------------------------------------------------------ #

def test_load_save_weights(learner, temp_rules_file):
    weights = {"rule_ranging": 0.7, "rule_volatile": 0.3}
    learner._save_weights(weights)
    loaded = learner._load_weights()
    assert loaded["rule_ranging"] == 0.7
    assert temp_rules_file.exists()


# ------------------------------------------------------------------ #
# Interval guard                                                       #
# ------------------------------------------------------------------ #

def test_evaluate_and_update_interval(learner):
    """evaluate_and_update must be a no-op on non-interval trade counts."""
    learner.evaluate_and_update(trades_count=10)
    learner.tracker.get_strategy_stats.assert_not_called()


# ------------------------------------------------------------------ #
# _aggregate_stats_for_state (replaces old "ALL" query bug)            #
# ------------------------------------------------------------------ #

def test_aggregate_stats_aggregates_all_strategies(learner):
    """Stats must be summed across all known strategy names, not queried as 'ALL'."""
    def side_effect(strategy_name, market_state=None):
        # Only "Dual Momentum" has trades for 'ranging'
        if strategy_name == "Dual Momentum" and market_state == "ranging":
            return {"win_rate": 0.6, "total_trades": 10, "profit_factor": 1.5}
        return {"win_rate": 0.0, "total_trades": 0, "profit_factor": 0.0}

    learner.tracker.get_strategy_stats.side_effect = side_effect
    result = learner._aggregate_stats_for_state("ranging")

    assert result["total_trades"] == 10
    assert abs(result["win_rate"] - 0.6) < 1e-6

    # Verify that each known strategy name was queried (not "ALL")
    called_strategy_names = {
        call.args[0] for call in learner.tracker.get_strategy_stats.call_args_list
    }
    assert "ALL" not in called_strategy_names
    for name in _ALL_STRATEGY_NAMES:
        assert name in called_strategy_names


# ------------------------------------------------------------------ #
# Weight adjustment                                                    #
# ------------------------------------------------------------------ #

def _make_stats_side_effect(state_map: dict):
    """Helper: return per-strategy stats based on market_state."""
    def side_effect(strategy_name, market_state=None, **_kwargs):
        return state_map.get(market_state, {"win_rate": 0.0, "total_trades": 0, "profit_factor": 0.0})
    return side_effect


def test_weight_increment_on_success(learner):
    """Win rate >= 55% must increase the corresponding rule weight by 0.05."""
    state_map = {
        "ranging":      {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "volatile":     {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "weak_trend":   {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "strong_trend": {"total_trades": 10, "win_rate": 0.65, "profit_factor": 2.0},
    }
    learner.tracker.get_strategy_stats.side_effect = _make_stats_side_effect(state_map)
    initial = learner.weights["rule_strong_trend"]

    learner.evaluate_and_update(20)

    assert learner.weights["rule_strong_trend"] == pytest.approx(initial + 0.05)


def test_weight_decrement_on_failure(learner):
    """Win rate <= 45% must decrease the corresponding rule weight by 0.05."""
    state_map = {
        "ranging":      {"total_trades": 10, "win_rate": 0.3, "profit_factor": 0.5},
        "volatile":     {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "weak_trend":   {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "strong_trend": {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
    }
    learner.tracker.get_strategy_stats.side_effect = _make_stats_side_effect(state_map)
    initial = learner.weights["rule_ranging"]

    learner.evaluate_and_update(20)

    assert learner.weights["rule_ranging"] == pytest.approx(initial - 0.05)


def test_weight_bounds_not_exceeded(learner):
    """Weight must stay within [0.1, 0.9] regardless of repeated adjustments."""
    learner.weights["rule_volatile"] = 0.9  # Already at max
    state_map = {
        "ranging":      {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "volatile":     {"total_trades": 10, "win_rate": 0.9, "profit_factor": 5.0},
        "weak_trend":   {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
        "strong_trend": {"total_trades": 0, "win_rate": 0.0, "profit_factor": 0.0},
    }
    learner.tracker.get_strategy_stats.side_effect = _make_stats_side_effect(state_map)

    learner.evaluate_and_update(20)

    assert learner.weights["rule_volatile"] <= 0.9


# ------------------------------------------------------------------ #
# scale_confidence (weight injection into FuzzyEngine)                 #
# ------------------------------------------------------------------ #

def test_scale_confidence_reduces_for_low_weight(learner):
    """A low weight (0.1) must reduce the raw confidence noticeably."""
    learner.weights["rule_ranging"] = 0.1
    raw = 0.8
    scaled = learner.scale_confidence("ranging", raw)
    assert scaled < raw


def test_scale_confidence_increases_for_high_weight(learner):
    """A high weight (0.9) should produce a higher scaled confidence than a low weight."""
    learner.weights["rule_ranging"] = 0.9
    high = learner.scale_confidence("ranging", 0.8)

    learner.weights["rule_ranging"] = 0.1
    low = learner.scale_confidence("ranging", 0.8)

    assert high > low


def test_scale_confidence_capped_at_one(learner):
    """Scaled confidence must never exceed 1.0."""
    learner.weights["rule_strong_trend"] = 0.9
    scaled = learner.scale_confidence("strong_trend", 1.0)
    assert scaled <= 1.0
