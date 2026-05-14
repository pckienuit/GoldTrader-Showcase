"""
Tests for Phase 6 — Adaptive Engine.

Covers:
  - Param bounds enforcement
  - MIN_TRADES guard (no learning before 100 trades)
  - Learning rate decay
  - Auto-revert when performance degrades
  - JSON state persistence (save/load round-trip)
  - Default params within bounds
"""

from __future__ import annotations

import json
import pytest
from pathlib import Path

from adaptive_engine import AdaptiveEngine, AdaptiveState, BOUNDS, DEFAULT_PARAMS


def make_engine(tmp_path: Path) -> AdaptiveEngine:
    state_path = str(tmp_path / "models" / "adaptive_state.json")
    return AdaptiveEngine(state_path=state_path)


# ─── Default params ───────────────────────────────────────────────────────────

class TestDefaultParams:
    def test_all_default_params_within_bounds(self):
        for key, value in DEFAULT_PARAMS.items():
            lo, hi = BOUNDS[key]
            assert lo <= value <= hi, f"{key}={value} outside bounds ({lo}, {hi})"

    def test_all_bound_keys_have_defaults(self):
        for key in BOUNDS:
            assert key in DEFAULT_PARAMS, f"Missing default for {key}"

    def test_get_params_returns_copy(self, tmp_path):
        """Mutating returned dict should not affect internal state."""
        engine = make_engine(tmp_path)
        params = engine.get_params()
        params["long_threshold"] = 99.0
        assert engine.get_params()["long_threshold"] != 99.0


# ─── MIN_TRADES guard ────────────────────────────────────────────────────────

class TestMinTradesGuard:
    def test_no_adaptation_before_100_trades(self, tmp_path):
        engine = make_engine(tmp_path)
        original_params = dict(engine.get_params())

        for i in range(99):
            engine.on_trade_closed(pnl=10.0, fuzzy_score=65.0, cluster_score=0.5, direction="LONG")

        # Should not have adapted yet
        assert engine.state.total_trades == 99
        assert engine.get_params() == original_params

    def test_is_active_false_before_100_trades(self, tmp_path):
        engine = make_engine(tmp_path)
        assert not engine.is_active

    def test_is_active_true_at_100_trades(self, tmp_path):
        engine = make_engine(tmp_path)
        for i in range(100):
            engine.on_trade_closed(10.0, 65.0, 0.5, "LONG")
        assert engine.is_active

    def test_total_trades_increments_each_call(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.on_trade_closed(5.0, 60.0, 0.3, "LONG")
        engine.on_trade_closed(-3.0, 40.0, -0.3, "SHORT")
        assert engine.state.total_trades == 2


# ─── Bounds enforcement ───────────────────────────────────────────────────────

class TestBoundsEnforcement:
    def test_clamp_utility_clamps_to_bounds(self, tmp_path):
        engine = make_engine(tmp_path)
        lo, hi = BOUNDS["long_threshold"]
        assert engine.clamp("long_threshold", lo - 10) == lo
        assert engine.clamp("long_threshold", hi + 10) == hi
        assert engine.clamp("long_threshold", (lo + hi) / 2) == pytest.approx((lo + hi) / 2)

    def test_params_always_within_bounds_after_many_updates(self, tmp_path):
        engine = make_engine(tmp_path)
        # Fast-track: set 100 baseline trades and trigger multiple adaptations
        engine.state.total_trades = 100
        engine.state.baseline_win_rate = 0.55
        engine.state.baseline_profit_factor = 1.5
        engine.state.baseline_params = dict(engine.get_params())

        # Simulate 150 losing trades (should tighten params toward upper bounds)
        for i in range(150):
            engine.on_trade_closed(-5.0, 40.0, -0.3, "SHORT")

        params = engine.get_params()
        for key, (lo, hi) in BOUNDS.items():
            assert lo <= params[key] <= hi, f"{key}={params[key]} out of bounds [{lo},{hi}]"


# ─── Auto-revert ──────────────────────────────────────────────────────────────

class TestAutoRevert:
    def test_should_revert_when_wr_and_pf_much_worse(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.state.baseline_win_rate = 0.60
        engine.state.baseline_profit_factor = 1.5
        # Simulate very bad window: 5 wins, 25 losses
        engine.state.wins_since_update = 5
        engine.state.trades_since_update = 30
        engine.state.gross_profit_since = 50.0
        engine.state.gross_loss_since = 250.0
        assert engine._should_revert() is True

    def test_should_not_revert_on_similar_performance(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.state.baseline_win_rate = 0.60
        engine.state.baseline_profit_factor = 1.5
        # Similar performance: 18 wins, 12 losses
        engine.state.wins_since_update = 18
        engine.state.trades_since_update = 30
        engine.state.gross_profit_since = 180.0
        engine.state.gross_loss_since = 120.0
        assert engine._should_revert() is False

    def test_revert_restores_baseline_params(self, tmp_path):
        engine = make_engine(tmp_path)
        original = dict(engine.state.params)
        # Modify params
        engine.state.params["long_threshold"] = 69.0
        engine.state.params["min_confidence"] = 0.59
        engine.state.baseline_params = original
        engine._revert_to_baseline()
        assert engine.get_params() == original

    def test_no_revert_when_only_wr_worse(self, tmp_path):
        """Both WR AND PF must be worse to trigger revert."""
        engine = make_engine(tmp_path)
        engine.state.baseline_win_rate = 0.60
        engine.state.baseline_profit_factor = 1.5
        # WR worse, but PF still ok
        engine.state.wins_since_update = 10
        engine.state.trades_since_update = 30
        engine.state.gross_profit_since = 200.0   # PF = 200/80 = 2.5 (better)
        engine.state.gross_loss_since = 80.0
        assert engine._should_revert() is False


# ─── Learning rate decay ─────────────────────────────────────────────────────

class TestLearningRateDecay:
    def test_learning_rate_decays_after_adaptation(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.state.total_trades = 100
        engine.state.baseline_win_rate = 0.55
        engine.state.baseline_profit_factor = 1.3
        engine.state.baseline_params = dict(engine.get_params())
        initial_lr = engine.state.learning_rate

        # Simulate a good window to trigger adaptation (not revert)
        engine.state.wins_since_update = 25
        engine.state.trades_since_update = engine.REVERT_IF_WORSE  # trigger evaluation
        engine.state.gross_profit_since = 250.0
        engine.state.gross_loss_since = 50.0

        # Manually call adapt
        engine._adapt(65.0, 0.5, 10.0, "LONG")
        assert engine.state.learning_rate < initial_lr

    def test_learning_rate_never_falls_below_floor(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.state.learning_rate = 0.0011
        engine.state.baseline_win_rate = 0.55
        engine.state.baseline_profit_factor = 1.3
        engine.state.baseline_params = dict(engine.get_params())
        engine.state.wins_since_update = 20
        engine.state.trades_since_update = 30
        engine.state.gross_profit_since = 200.0
        engine.state.gross_loss_since = 100.0

        for _ in range(500):  # many decays
            engine._adapt(65.0, 0.5, 10.0, "LONG")

        assert engine.state.learning_rate >= 0.001


# ─── Persistence ─────────────────────────────────────────────────────────────

class TestPersistence:
    def test_save_creates_json_file(self, tmp_path):
        engine = make_engine(tmp_path)
        engine._save()
        assert engine.state_path.exists()

    def test_save_load_round_trip(self, tmp_path):
        engine1 = make_engine(tmp_path)
        engine1.state.total_trades = 42
        engine1.state.params["long_threshold"] = 68.0
        engine1.state.learning_rate = 0.015
        engine1._save()

        engine2 = AdaptiveEngine(state_path=str(engine1.state_path))
        assert engine2.state.total_trades == 42
        assert engine2.state.params["long_threshold"] == pytest.approx(68.0)
        assert engine2.state.learning_rate == pytest.approx(0.015)

    def test_corrupt_json_starts_fresh(self, tmp_path):
        path = tmp_path / "models" / "adaptive_state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("INVALID JSON{{{")

        engine = AdaptiveEngine(state_path=str(path))
        # Should start fresh without crashing
        assert engine.state.total_trades == 0

    def test_reset_clears_state(self, tmp_path):
        engine = make_engine(tmp_path)
        engine.state.total_trades = 200
        engine.state.params["long_threshold"] = 69.0
        engine.reset()
        assert engine.state.total_trades == 0
        assert engine.get_params() == DEFAULT_PARAMS


# ─── Baseline setting ─────────────────────────────────────────────────────────

class TestBaselineSetting:
    def test_baseline_set_at_min_trades(self, tmp_path):
        engine = make_engine(tmp_path)
        # Add 100 trades with 60% WR
        for i in range(100):
            pnl = 10.0 if i % 5 != 0 else -5.0  # 80% WR
            engine.on_trade_closed(pnl, 65.0, 0.4, "LONG")

        # Baseline should now be set
        assert engine.state.baseline_win_rate > 0.0
        assert engine.state.baseline_profit_factor > 0.0

    def test_baseline_profit_factor_positive(self, tmp_path):
        engine = make_engine(tmp_path)
        for i in range(100):
            pnl = 10.0 if i % 2 == 0 else -5.0  # 50% WR, PF=2
            engine.on_trade_closed(pnl, 65.0, 0.4, "LONG")
        assert engine.state.baseline_profit_factor > 0.0
