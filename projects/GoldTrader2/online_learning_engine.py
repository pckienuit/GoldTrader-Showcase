"""
Online Learning Engine - Continuous Learning Architecture
Layer 1: Online Volatility Learning with 5 extensions

Extensions:
1. Session-Specific Weights - Different weights per regime+session combo
2. Volatility Regime Weights - ATR percentile dimension
3. Exponential Decay on Errors - Recent errors weigh more
4. Real Component Predictions - Proper feedback from VolatilityEnsemble
5. News Proximity Scaling - Adjust weights near news events

Author: GoldTrader2 Enhanced Learning System
"""

import numpy as np
import json
import os
from datetime import datetime, timedelta
from collections import deque
import config
import utils

logger = utils.setup_logging()


# ========================================
# SESSION NAMES (canonical)
# ========================================
VALID_SESSIONS = ['ASIA', 'EUROPE', 'EU-US OVERLAP', 'US', 'NIGHT']

# Map various session name forms to canonical keys used in context_weights
_SESSION_KEY_MAP = {
    'ASIA': 'ASIA',
    'EUROPE': 'EUROPE',
    'EU-US OVERLAP': 'OVERLAP',
    'EU_US_OVERLAP': 'OVERLAP',
    'OVERLAP': 'OVERLAP',
    'US': 'US',
    'LATE_US': 'US',
    'NIGHT': 'NIGHT',
}


def _session_key(session_name):
    """Convert session name to canonical short key."""
    return _SESSION_KEY_MAP.get(session_name, 'US')


def _vol_level(atr_value, recent_atrs):
    """Classify volatility level from ATR percentile.

    recent_atrs: list/array of recent ATR values (e.g. last 200 bars).
    Returns one of: LOW_VOL, MEDIUM_VOL, HIGH_VOL, EXTREME.
    """
    if len(recent_atrs) < 10:
        return 'MEDIUM_VOL'
    arr = np.array(recent_atrs)
    p25 = np.percentile(arr, 25)
    p75 = np.percentile(arr, 75)
    p95 = np.percentile(arr, 95)
    if atr_value > p95:
        return 'EXTREME'
    if atr_value > p75:
        return 'HIGH_VOL'
    if atr_value < p25:
        return 'LOW_VOL'
    return 'MEDIUM_VOL'


# ========================================
# LAYER 1: ONLINE VOLATILITY LEARNING
# ========================================

class OnlineVolatilityLearner:
    """
    Continuously update Volatility Ensemble weights based on prediction accuracy.

    Dimensions:
      - Regime (SIDEWAYS / MILD_TREND / TRENDING / STRONG_TREND / PENDING_BREAKOUT)
      - Session (ASIA / EUROPE / OVERLAP / US / NIGHT)
      - Volatility level (LOW_VOL / MEDIUM_VOL / HIGH_VOL / EXTREME)

    Extensions over the original:
      1. Session-specific weights (regime x session)
      2. Volatility-regime weights (regime x vol_level)
      3. Exponential decay on component errors
      4. Designed for real component predictions (fixed feedback)
      5. News proximity weight scaling
    """

    REGIMES = ['SIDEWAYS', 'MILD_TREND', 'TRENDING', 'STRONG_TREND', 'PENDING_BREAKOUT']
    SESSIONS = ['ASIA', 'EUROPE', 'OVERLAP', 'US', 'NIGHT']
    VOL_LEVELS = ['LOW_VOL', 'MEDIUM_VOL', 'HIGH_VOL', 'EXTREME']
    COMPONENT_NAMES = ['atr_short', 'atr_long', 'std', 'parkinson', 'garman_klass']

    # Default weight presets tuned for Gold M1/M5
    _DEFAULT_WEIGHTS = np.array([0.35, 0.20, 0.15, 0.15, 0.15])

    # Session-aware defaults (regime_session)
    _SESSION_DEFAULTS = {
        # ASIA: low vol, ATR-14 reliable
        'SIDEWAYS_ASIA':       np.array([0.40, 0.25, 0.10, 0.12, 0.13]),
        'SIDEWAYS_EUROPE':     np.array([0.25, 0.15, 0.15, 0.22, 0.23]),
        'SIDEWAYS_OVERLAP':    np.array([0.20, 0.15, 0.15, 0.25, 0.25]),
        'TRENDING_EUROPE':     np.array([0.15, 0.10, 0.15, 0.30, 0.30]),
        'TRENDING_US':         np.array([0.20, 0.20, 0.10, 0.25, 0.25]),
        'STRONG_TREND_OVERLAP': np.array([0.15, 0.15, 0.10, 0.30, 0.30]),
    }

    # Volatility-level defaults (regime_vol)
    _VOL_DEFAULTS = {
        'SIDEWAYS_LOW_VOL':    np.array([0.40, 0.25, 0.10, 0.12, 0.13]),
        'SIDEWAYS_HIGH_VOL':   np.array([0.20, 0.20, 0.15, 0.22, 0.23]),
        'TRENDING_HIGH_VOL':   np.array([0.15, 0.15, 0.10, 0.30, 0.30]),
    }

    def __init__(self, initial_weights=None):
        """Initialize online learner with multi-dimensional context weights."""
        self.logger = logger

        self._base_weights = np.array(initial_weights) if initial_weights is not None else self._DEFAULT_WEIGHTS.copy()

        # Learning rate
        self.learning_rate = getattr(config, 'ONLINE_VOLATILITY_LEARNING_RATE', 0.05)

        # Exponential decay factor for error weighting (Extension 3)
        self.decay_factor = 0.97

        # Update frequency
        self.update_frequency = getattr(config, 'ONLINE_VOLATILITY_UPDATE_FREQUENCY', 10)

        # Context-keyed weights: "REGIME_SESSION" -> np.array(5)
        self.context_weights = {}
        # Seed session defaults
        for key, w in self._SESSION_DEFAULTS.items():
            self.context_weights[key] = w.copy()

        # Volatility-keyed weights: "REGIME_VOLLEVEL" -> np.array(5)
        self.vol_weights = {}
        for key, w in self._VOL_DEFAULTS.items():
            self.vol_weights[key] = w.copy()

        # Legacy regime-only weights (always maintained as fallback)
        self.regime_weights = {r: self._base_weights.copy() for r in self.REGIMES}

        # Per-context component errors: key -> [deque]*5
        self._context_errors = {}  # context_key -> [deque(maxlen=50)]*5
        # Per-context prediction errors
        self._context_pred_errors = {}  # context_key -> deque(maxlen=100)

        # Counters
        self.update_count = 0
        self.trades_since_update = 0
        self.total_trades_recorded = 0

        # ATR history for percentile computation (Extension 2)
        self.recent_atrs = deque(maxlen=200)

        self.logger.info("Online Volatility Learner initialized (5 extensions enabled)")

    # ------------------------------------------------------------------
    # Context key helpers
    # ------------------------------------------------------------------
    def _ctx_key(self, regime, session):
        """Build regime_session context key."""
        return f"{regime}_{_session_key(session)}"

    def _vol_key(self, regime, vol_level):
        """Build regime_vol context key."""
        return f"{regime}_{vol_level}"

    def _ensure_context(self, key):
        """Ensure error deques exist for a context key."""
        if key not in self._context_errors:
            self._context_errors[key] = [deque(maxlen=50) for _ in range(5)]
        if key not in self._context_pred_errors:
            self._context_pred_errors[key] = deque(maxlen=100)

    # ------------------------------------------------------------------
    # News proximity scaling (Extension 5)
    # ------------------------------------------------------------------
    def _get_news_scaling(self):
        """Return additive weight adjustments based on news proximity.

        Returns (adjustments_array_5, label_str) or (None, '').
        """
        try:
            from news_filter import NewsFilter
            nf = NewsFilter.__new__(NewsFilter)
            # Reuse the singleton-like pattern: import events from running instance
            # We'll rely on the events already fetched in main loop
            nf.enabled = getattr(config, 'NEWS_FILTER_ENABLED', False)
            if not nf.enabled:
                return None, ''

            # Try to get next event from a fresh instance (calendar already cached)
            nf_real = NewsFilter()
            next_event = nf_real.get_next_news_event()
            if next_event is None:
                return None, ''

            event_time = next_event['time']
            now = datetime.now()
            if event_time.tzinfo is not None:
                event_time = event_time.replace(tzinfo=None)

            delta = (event_time - now).total_seconds() / 60.0  # minutes

            if 0 < delta <= 30:
                # Before news (30 min window): boost ATR-50 and GK
                adj = np.array([0.0, +0.15, 0.0, 0.0, +0.10])
                return adj, 'PRE_NEWS'
            elif -15 <= delta <= 0:
                # After news (15 min window): boost ATR-14, reduce StdDev
                adj = np.array([+0.20, 0.0, -0.10, 0.0, 0.0])
                return adj, 'POST_NEWS'

        except Exception:
            pass
        return None, ''

    # ------------------------------------------------------------------
    # Record prediction (main entry point)
    # ------------------------------------------------------------------
    def record_prediction(self, predicted_atr, actual_atr, component_predictions,
                          regime='SIDEWAYS', session='US', vol_level=None):
        """
        Record a volatility prediction and its outcome.

        predicted_atr: Ensemble prediction
        actual_atr: Actual realized ATR
        component_predictions: [atr14, atr50, std, parkinson, gk]
        regime: Current market regime
        session: Current trading session name
        vol_level: Volatility level (auto-computed if None)
        """
        if actual_atr <= 0:
            return

        # Track ATR for percentile
        self.recent_atrs.append(actual_atr)

        # Auto-compute vol_level if needed
        if vol_level is None:
            vol_level = _vol_level(actual_atr, list(self.recent_atrs))

        # Context keys
        ctx_key = self._ctx_key(regime, session)
        vlv_key = self._vol_key(regime, vol_level)
        regime_key = regime

        # Ensure storage
        for k in [ctx_key, vlv_key, regime_key]:
            self._ensure_context(k)

        # Overall prediction error
        pred_error = abs(predicted_atr - actual_atr)
        for k in [ctx_key, vlv_key, regime_key]:
            self._context_pred_errors[k].append(pred_error)

        # Per-component errors
        for i, pred in enumerate(component_predictions):
            comp_error = abs(pred - actual_atr)
            for k in [ctx_key, vlv_key, regime_key]:
                self._context_errors[k][i].append(comp_error)

        self.trades_since_update += 1
        self.total_trades_recorded += 1

        # Update weights if enough samples accumulated
        if self.trades_since_update >= self.update_frequency:
            self._update_weights_for_context(ctx_key, self.context_weights)
            self._update_weights_for_context(vlv_key, self.vol_weights)
            self._update_weights_for_context(regime_key, self.regime_weights)
            self.trades_since_update = 0
            self.update_count += 1

            self.logger.info(
                "Volatility weights updated (#%d) for [%s / %s / %s]",
                self.update_count, ctx_key, vlv_key, regime_key
            )

    # ------------------------------------------------------------------
    # Weight update with exponential decay (Extension 3)
    # ------------------------------------------------------------------
    def _update_weights_for_context(self, key, weight_dict):
        """Update weights for a single context key using exponential-decay errors."""
        if key not in self._context_errors:
            return

        errors_deques = self._context_errors[key]

        # Need at least 5 samples per component
        if any(len(d) < 5 for d in errors_deques):
            return

        # Compute exponential-decay weighted mean error per component
        mean_errors = np.ones(5)
        for i in range(5):
            errors = list(errors_deques[i])
            n = len(errors)
            # Decay weights: newest=1.0, oldest=decay^(n-1)
            time_weights = np.array([self.decay_factor ** (n - 1 - j) for j in range(n)])
            weighted_sum = sum(e * w for e, w in zip(errors, time_weights))
            total_w = time_weights.sum()
            mean_errors[i] = weighted_sum / total_w if total_w > 0 else 1.0

        # Inverse error weighting
        inverse_errors = 1.0 / (mean_errors + 0.01)
        new_weights = inverse_errors / inverse_errors.sum()

        # Get old weights (or default)
        old_weights = weight_dict.get(key, self._base_weights.copy())
        if isinstance(old_weights, list):
            old_weights = np.array(old_weights)

        # Smooth update
        updated = (1 - self.learning_rate) * old_weights + self.learning_rate * new_weights
        updated = updated / updated.sum()

        weight_dict[key] = updated

        # Log improvement for this context
        pred_errors = self._context_pred_errors.get(key)
        if pred_errors and len(pred_errors) >= 20:
            recent = np.mean(list(pred_errors)[-10:])
            older = np.mean(list(pred_errors)[-20:-10])
            if older > 0:
                pct = (older - recent) / older * 100
                self.logger.info(
                    "  [%s] accuracy: %+.1f%% (old=%.4f, new=%.4f)",
                    key, pct, older, recent
                )

    # ------------------------------------------------------------------
    # Get weights (used by VolatilityEnsemble)
    # ------------------------------------------------------------------
    def get_weights(self, regime='SIDEWAYS', session=None, vol_level=None, news_scaling=True):
        """
        Get optimal weights for the given context.

        Priority: context_weights (regime+session) > vol_weights > regime_weights > default.
        Optionally applies news proximity scaling (Extension 5).
        """
        weights = None

        # 1. Try regime+session
        if session is not None:
            ctx_key = self._ctx_key(regime, session)
            if ctx_key in self.context_weights:
                weights = self.context_weights[ctx_key].copy()

        # 2. Try regime+vol_level
        if weights is None and vol_level is not None:
            vlv_key = self._vol_key(regime, vol_level)
            if vlv_key in self.vol_weights:
                weights = self.vol_weights[vlv_key].copy()

        # 3. Regime-only
        if weights is None and regime in self.regime_weights:
            w = self.regime_weights[regime]
            weights = np.array(w) if isinstance(w, list) else w.copy()

        # 4. Default
        if weights is None:
            weights = self._base_weights.copy()

        # Extension 5: News proximity scaling
        if news_scaling:
            adj, label = self._get_news_scaling()
            if adj is not None:
                weights = weights + adj
                # Clamp negatives, re-normalize
                weights = np.maximum(weights, 0.02)
                weights = weights / weights.sum()
                self.logger.debug("News scaling applied (%s)", label)

        return weights

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def save_state(self, path=None):
        """Save learner state to JSON."""
        if path is None:
            path = getattr(config, 'ONLINE_VOLATILITY_MODEL_PATH', 'models/online_volatility_learner.json')

        def _to_list(d):
            return {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in d.items()}

        state = {
            'base_weights': self._base_weights.tolist(),
            'context_weights': _to_list(self.context_weights),
            'vol_weights': _to_list(self.vol_weights),
            'regime_weights': _to_list(self.regime_weights),
            'update_count': self.update_count,
            'total_trades_recorded': self.total_trades_recorded,
            'learning_rate': self.learning_rate,
            'decay_factor': self.decay_factor,
            'recent_atrs': list(self.recent_atrs),
            'timestamp': datetime.now().isoformat(),
        }

        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else '.', exist_ok=True)
        with open(path, 'w') as f:
            json.dump(state, f, indent=2)

        self.logger.debug("Volatility learner state saved: %s", path)

    def load_state(self, path=None):
        """Load learner state from JSON."""
        if path is None:
            path = getattr(config, 'ONLINE_VOLATILITY_MODEL_PATH', 'models/online_volatility_learner.json')

        if not os.path.exists(path):
            self.logger.warning("No saved state found: %s", path)
            return False

        try:
            with open(path, 'r') as f:
                state = json.load(f)

            self._base_weights = np.array(state.get('base_weights', self._DEFAULT_WEIGHTS))
            self.context_weights = {k: np.array(v) for k, v in state.get('context_weights', {}).items()}
            self.vol_weights = {k: np.array(v) for k, v in state.get('vol_weights', {}).items()}
            self.regime_weights = {k: np.array(v) for k, v in state.get('regime_weights', {}).items()}
            self.update_count = state.get('update_count', 0)
            self.total_trades_recorded = state.get('total_trades_recorded', 0)
            self.learning_rate = state.get('learning_rate', 0.05)
            self.decay_factor = state.get('decay_factor', 0.97)
            self.recent_atrs = deque(state.get('recent_atrs', []), maxlen=200)

            self.logger.info(
                "Volatility learner state loaded: %d updates, %d trades",
                self.update_count, self.total_trades_recorded
            )
            return True

        except Exception as e:
            self.logger.error("Failed to load state: %s", e)
            return False


# ========================================
# MAIN INTEGRATION API
# ========================================

class OnlineLearningEngine:
    """
    Main interface for online learning system.

    Only Layer 1 (Online Volatility Learning) is active.
    Layers 2-4 (SAC / PER / MetaController) have been removed.
    """

    def __init__(self):
        """Initialize online learning system (Layer 1 only)."""
        self.logger = logger
        self.volatility_learner = OnlineVolatilityLearner()

        self.logger.info("=" * 60)
        self.logger.info("ONLINE LEARNING ENGINE INITIALIZED")
        self.logger.info("=" * 60)
        self.logger.info("[Layer 1] Online Volatility Learning (5 extensions)")
        self.logger.info("  - Session-specific weights")
        self.logger.info("  - Volatility-regime weights")
        self.logger.info("  - Exponential decay errors")
        self.logger.info("  - Real component predictions")
        self.logger.info("  - News proximity scaling")
        self.logger.info("=" * 60)

    def get_optimal_volatility_weights(self, regime='SIDEWAYS', session=None, vol_level=None):
        """Get learned volatility weights for the given context."""
        return self.volatility_learner.get_weights(regime, session=session, vol_level=vol_level)

    def record_trade(self, trade_data):
        """
        Record completed trade for learning.

        trade_data: dict with:
            - state: market state when trade opened
            - volatility: {'predicted': float, 'actual': float, 'components': [5]}
            - performance: {'profit': float, ...}  (logged but not used for weight update)
        """
        vol_data = trade_data.get('volatility', {})
        state = trade_data.get('state', {})

        if vol_data:
            self.volatility_learner.record_prediction(
                predicted_atr=vol_data.get('predicted', 0),
                actual_atr=vol_data.get('actual', 0),
                component_predictions=vol_data.get('components', [0] * 5),
                regime=state.get('regime', 'SIDEWAYS'),
                session=state.get('session', 'US'),
            )

        self.logger.debug("Trade recorded for online learning")

    def save_all_models(self):
        """Save all learner states."""
        self.volatility_learner.save_state()
        self.logger.info("Online learning models saved")

    def load_all_models(self):
        """Load all learner states."""
        self.volatility_learner.load_state()
        self.logger.info("Online learning models loaded")


# ========================================
# TESTING
# ========================================

if __name__ == "__main__":
    print("=" * 60)
    print("ONLINE LEARNING ENGINE - UNIT TEST")
    print("=" * 60)

    engine = OnlineLearningEngine()

    sessions = ['ASIA', 'EUROPE', 'EU-US OVERLAP', 'US']
    regimes = ['SIDEWAYS', 'TRENDING', 'MILD_TREND']

    print("\nSimulating 25 trades across sessions/regimes...")
    for i in range(25):
        regime = np.random.choice(regimes)
        session = np.random.choice(sessions)
        actual_atr = np.random.uniform(1.0, 5.0)

        # Simulate real component predictions (different values)
        components = [
            actual_atr * np.random.uniform(0.8, 1.2),  # ATR-14
            actual_atr * np.random.uniform(0.7, 1.1),  # ATR-50
            actual_atr * np.random.uniform(0.3, 0.8),  # StdDev
            actual_atr * np.random.uniform(0.9, 1.3),  # Parkinson
            actual_atr * np.random.uniform(0.9, 1.4),  # GK
        ]
        predicted = sum(c * w for c, w in zip(components, [0.35, 0.20, 0.15, 0.15, 0.15]))

        trade_data = {
            'state': {'regime': regime, 'session': session},
            'volatility': {
                'predicted': predicted,
                'actual': actual_atr,
                'components': components,
            },
            'performance': {'profit': np.random.uniform(-50, 100)},
        }
        engine.record_trade(trade_data)

    print("\nLearned context weights:")
    for key, w in sorted(engine.volatility_learner.context_weights.items()):
        labels = ['ATR14', 'ATR50', 'Std', 'Park', 'GK']
        w_str = ', '.join(f"{l}={v:.3f}" for l, v in zip(labels, w))
        print(f"  {key}: {w_str}")

    engine.save_all_models()
    print("\n[OK] All models saved")

    print("\n" + "=" * 60)
    print("ONLINE LEARNING ENGINE TEST COMPLETE")
    print("=" * 60)
