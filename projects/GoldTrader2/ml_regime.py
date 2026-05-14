"""
Adaptive M1 Gold Grid Bot - ML Regime Prediction Module
Machine Learning for volatility prediction and regime classification

Supports two versions:
- V1: RandomForest (default, more stable)
- V2: LightGBM (faster on CPU servers)

Set ML_MODEL_VERSION in config.py to switch.
"""

import warnings
warnings.filterwarnings('ignore', message='.*sklearn.utils.parallel.*')

import pandas as pd
import numpy as np
import pickle
import os
from datetime import datetime
from sklearn.ensemble import RandomForestRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_squared_error, r2_score
import config
import utils
from data_provider import DataProvider

# Import Adaptive Parameter Engine for data-driven parameters
try:
    from learning_engine import get_adaptive_engine
except ImportError:
    get_adaptive_engine = None

logger = utils.setup_logging()


# =============================================================================
# VOLATILITY ENSEMBLE - Replaces unreliable ML ATR prediction
# =============================================================================
class VolatilityEnsemble:
    """
    Ensemble of multiple volatility measures for robust ATR estimation.
    
    This replaces the problematic ML-based ATR prediction (R²=0.11) with a
    weighted ensemble of proven volatility estimators:
    
    1. ATR-14 (short-term): Responsive to recent volatility
    2. ATR-50 (long-term): Baseline volatility level
    3. Rolling StdDev: Standard deviation of returns
    4. Parkinson: High-Low range-based (more efficient than StdDev)
    5. Garman-Klass: OHLC-based (most efficient for intraday)
    
    Weights can be:
    - Fixed (from config)
    - Adaptive (learned from prediction accuracy)
    - Online Learning (continuous adaptation - NEW)
    """
    
    HISTORY_SIZE = 100  # Track last 100 predictions for weight optimization
    
    def __init__(self, online_learning_engine=None):
        """Initialize Volatility Ensemble
        
        online_learning_engine: OnlineLearningEngine instance (optional)
        """
        self.logger = logger
        
        # Online learning integration
        self.online_engine = online_learning_engine
        
        # Default weights from config
        self.weights = {
            'atr_short': getattr(config, 'VOL_ENSEMBLE_ATR_SHORT_WEIGHT', 0.35),
            'atr_long': getattr(config, 'VOL_ENSEMBLE_ATR_LONG_WEIGHT', 0.20),
            'std': getattr(config, 'VOL_ENSEMBLE_STD_WEIGHT', 0.15),
            'parkinson': getattr(config, 'VOL_ENSEMBLE_PARKINSON_WEIGHT', 0.15),
            'garman_klass': getattr(config, 'VOL_ENSEMBLE_GARMAN_KLASS_WEIGHT', 0.15),
        }
        
        # Prediction history for adaptive weights
        # Each entry: {'timestamp': dt, 'predictions': {measure: value}, 'actual': actual_atr}
        self.prediction_history = []
        
        # Performance tracking per measure
        self.measure_errors = {k: [] for k in self.weights.keys()}
        
        self.logger.info(
            f"VolatilityEnsemble initialized with weights: "
            f"ATR14={self.weights['atr_short']:.2f}, ATR50={self.weights['atr_long']:.2f}, "
            f"StdDev={self.weights['std']:.2f}, Parkinson={self.weights['parkinson']:.2f}, "
            f"GK={self.weights['garman_klass']:.2f}"
        )
    
    def _calculate_parkinson_volatility(self, data, period=14):
        """
        Calculate Parkinson volatility estimator (High-Low based)
        
        More efficient than standard deviation as it uses the full price range.
        Parkinson (1980) showed this is ~5x more efficient than close-close.
        
        Formula: σ = sqrt(1/(4*n*ln(2)) * Σ(ln(H/L))²)
        
        Returns: volatility in price units (same as ATR)
        """
        if len(data) < period:
            return np.nan
        
        # Validate OHLC columns exist
        if 'high' not in data.columns or 'low' not in data.columns:
            self.logger.warning("Parkinson: missing 'high' or 'low' columns, returning NaN")
            return np.nan
        
        # Use last 'period' bars
        high = data['high'].iloc[-period:].values
        low = data['low'].iloc[-period:].values
        
        # Avoid division by zero
        low = np.where(low == 0, 0.0001, low)
        
        # Log ratio squared
        log_hl_sq = np.log(high / low) ** 2
        
        # Parkinson formula
        volatility = np.sqrt(log_hl_sq.sum() / (4 * period * np.log(2)))
        
        # Scale to match ATR units (multiply by average price)
        avg_price = (data['high'].iloc[-period:].mean() + data['low'].iloc[-period:].mean()) / 2
        
        return volatility * avg_price
    
    def _calculate_garman_klass_volatility(self, data, period=14):
        """
        Calculate Garman-Klass volatility estimator (OHLC based)
        
        Uses all OHLC data, making it the most efficient estimator.
        Garman & Klass (1980) showed this is ~7.4x more efficient than close-close.
        
        Formula: σ² = 0.5*(ln(H/L))² - (2*ln(2)-1)*(ln(C/O))²
        
        Returns: volatility in price units (same as ATR)
        """
        if len(data) < period:
            return np.nan
        
        # Validate OHLC columns exist
        required_cols = ['high', 'low', 'open', 'close']
        missing_cols = [c for c in required_cols if c not in data.columns]
        if missing_cols:
            self.logger.warning(f"Garman-Klass: missing columns {missing_cols}, returning NaN")
            return np.nan
        
        # Use last 'period' bars
        high = data['high'].iloc[-period:].values
        low = data['low'].iloc[-period:].values
        open_p = data['open'].iloc[-period:].values
        close = data['close'].iloc[-period:].values
        
        # Avoid division by zero
        low = np.where(low == 0, 0.0001, low)
        open_p = np.where(open_p == 0, 0.0001, open_p)
        
        # Garman-Klass components
        log_hl = np.log(high / low)
        log_co = np.log(close / open_p)
        
        # Variance per bar
        var_per_bar = 0.5 * log_hl**2 - (2 * np.log(2) - 1) * log_co**2
        
        # Average variance and convert to volatility
        avg_var = np.mean(var_per_bar)
        volatility = np.sqrt(np.abs(avg_var))  # abs to handle numerical issues
        
        # Scale to match ATR units
        avg_price = (data['high'].iloc[-period:].mean() + data['low'].iloc[-period:].mean()) / 2
        
        return volatility * avg_price
    
    def _calculate_rolling_std_volatility(self, data, period=20):
        """
        Calculate rolling standard deviation of close prices
        
        Returns: volatility in price units (same scale as ATR)
        """
        if len(data) < period:
            return np.nan
        
        # Validate 'close' column exists
        if 'close' not in data.columns:
            self.logger.warning("Rolling StdDev: missing 'close' column, returning NaN")
            return np.nan
        
        # Method 1: Direct StdDev of price changes (same scale as ATR)
        # This measures the standard deviation of price movements, 
        # which should be comparable to ATR (average range)
        close = data['close'].iloc[-period:].values
        price_changes = np.abs(np.diff(close))  # Absolute price changes
        
        # StdDev of absolute changes - similar scale to ATR
        std_vol = np.std(price_changes)
        
        # Alternative: use simple std of close prices over period
        # But ATR-like measure is more comparable
        return std_vol
    
    def get_all_volatility_measures(self, data):
        """
        Calculate all volatility measures from the data
        
        data: DataFrame with OHLC and ATR columns
        Returns: dict of {measure_name: value}
        """
        atr_short_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        atr_long_col = f'atr_{config.FEATURE_ATR_LONG_PERIOD}'
        
        measures = {}
        
        # ATR-14 (short-term)
        if atr_short_col in data.columns:
            measures['atr_short'] = data[atr_short_col].iloc[-1]
        else:
            measures['atr_short'] = np.nan
        
        # ATR-50 (long-term)
        if atr_long_col in data.columns:
            measures['atr_long'] = data[atr_long_col].iloc[-1]
        else:
            measures['atr_long'] = np.nan
        
        # Rolling StdDev
        measures['std'] = self._calculate_rolling_std_volatility(data, period=20)
        
        # Parkinson (High-Low)
        measures['parkinson'] = self._calculate_parkinson_volatility(data, period=14)
        
        # Garman-Klass (OHLC)
        measures['garman_klass'] = self._calculate_garman_klass_volatility(data, period=14)
        
        return measures
    
    def get_adaptive_volatility(self, data, regime='SIDEWAYS'):
        """
        Get weighted ensemble volatility estimate
        
        Uses adaptive weights if enabled, otherwise fixed weights from config.
        PRIORITY: Online learning weights if available.
        
        data: DataFrame with OHLC and indicator data
        regime: Current market regime for regime-specific weights
        Returns: (ensemble_volatility, individual_measures_dict)
        """
        # Get all measures
        measures = self.get_all_volatility_measures(data)
        
        # Filter out NaN measures
        valid_measures = {k: v for k, v in measures.items() if not pd.isna(v) and v > 0}
        
        if not valid_measures:
            self.logger.warning("No valid volatility measures available, using ATR-14 fallback")
            atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
            if atr_col in data.columns:
                return data[atr_col].iloc[-1], measures
            return config.BASELINE_ATR, measures
        
        # PRIORITY: Use online learning weights if available
        if self.online_engine and getattr(config, 'ONLINE_VOLATILITY_ENABLED', False):
            try:
                # Get session and vol_level for multi-dimensional lookup
                import utils as _utils
                _session_name = _utils.get_current_session().get('name', 'US')
                learned_weights = self.online_engine.get_optimal_volatility_weights(
                    regime, session=_session_name
                )
                # Convert to dict format
                weight_keys = ['atr_short', 'atr_long', 'std', 'parkinson', 'garman_klass']
                self.weights = {k: learned_weights[i] for i, k in enumerate(weight_keys)}
                self.logger.debug(
                    "Using ONLINE learned weights for %s/%s", regime, _session_name
                )
            except Exception as e:
                self.logger.warning("Failed to get online weights: %s. Falling back to adaptive.", e)
        # FALLBACK: Update weights if adaptive mode enabled
        elif getattr(config, 'VOL_ENSEMBLE_ADAPTIVE_WEIGHTS', True):
            self._update_adaptive_weights()
        
        # Calculate weighted average (only for valid measures)
        total_weight = 0
        weighted_sum = 0
        
        for measure_name, value in valid_measures.items():
            weight = self.weights.get(measure_name, 0)
            if weight > 0:
                weighted_sum += value * weight
                total_weight += weight
        
        if total_weight == 0:
            # Fallback to simple average
            ensemble_vol = sum(valid_measures.values()) / len(valid_measures)
        else:
            # Normalize weights
            ensemble_vol = weighted_sum / total_weight
        
        # CLAMP: Prevent extreme ensemble values
        # ATR should be between 0.1 (very calm) and 15.0 (extreme volatility) for Gold
        # Raised from 5.0 to 15.0 because actual ATR frequently reaches 8-14 on M5
        # The adaptive ceiling prevents over-clamping that distorted SL/TP calculations
        min_atr = 0.10
        max_atr = 15.0
        if ensemble_vol < min_atr:
            self.logger.warning(f"Ensemble ATR too low ({ensemble_vol:.4f}), clamped to {min_atr}")
            ensemble_vol = min_atr
        elif ensemble_vol > max_atr:
            self.logger.warning(f"Ensemble ATR too high ({ensemble_vol:.2f}), clamped to {max_atr}")
            ensemble_vol = max_atr
        
        # OUTLIER PROTECTION: If ensemble differs from ATR-14 by more than 3x, blend
        atr_short_val = valid_measures.get('atr_short')
        if atr_short_val is not None and atr_short_val > 0:
            ratio = ensemble_vol / atr_short_val
            if ratio > 3.0 or ratio < 0.33:
                blended = (ensemble_vol + atr_short_val) / 2
                self.logger.warning(
                    f"Ensemble ATR ({ensemble_vol:.2f}) diverges {ratio:.1f}x from ATR-14 "
                    f"({atr_short_val:.2f}). Blending to {blended:.2f}"
                )
                ensemble_vol = blended
        
        self.logger.debug(
            f"Ensemble volatility: {ensemble_vol:.2f} "
            f"(ATR14={measures.get('atr_short', 0):.2f}, ATR50={measures.get('atr_long', 0):.2f}, "
            f"StdDev={measures.get('std', 0):.2f}, Parkinson={measures.get('parkinson', 0):.2f}, "
            f"GK={measures.get('garman_klass', 0):.2f})"
        )
        
        return ensemble_vol, measures
    
    def record_prediction(self, predicted_measures, actual_atr):
        """
        Record a prediction and actual result for adaptive weight learning
        
        predicted_measures: dict of {measure_name: predicted_value}
        actual_atr: the actual ATR that was realized
        """
        # Add to history
        self.prediction_history.append({
            'timestamp': datetime.now(),
            'predictions': predicted_measures.copy(),
            'actual': actual_atr
        })
        
        # Trim history
        if len(self.prediction_history) > self.HISTORY_SIZE:
            self.prediction_history.pop(0)
        
        # Calculate errors per measure
        for measure_name, predicted in predicted_measures.items():
            if not pd.isna(predicted) and predicted > 0:
                # Absolute percentage error
                error = abs(predicted - actual_atr) / actual_atr
                self.measure_errors[measure_name].append(error)
                
                # Trim error history
                if len(self.measure_errors[measure_name]) > self.HISTORY_SIZE:
                    self.measure_errors[measure_name].pop(0)
    
    def _update_adaptive_weights(self):
        """
        Update weights based on recent prediction accuracy
        
        Measures with lower errors get higher weights.
        Uses inverse error weighting.
        """
        min_samples = 10
        
        # Check if we have enough data
        if len(self.prediction_history) < min_samples:
            return  # Keep default weights
        
        # Calculate average error per measure
        avg_errors = {}
        for measure_name, errors in self.measure_errors.items():
            if len(errors) >= min_samples:
                avg_errors[measure_name] = np.mean(errors[-min_samples:])
        
        if not avg_errors:
            return  # Keep default weights
        
        # Inverse error weighting (lower error = higher weight)
        # Add small epsilon to avoid division by zero
        epsilon = 0.01
        inverse_errors = {k: 1.0 / (v + epsilon) for k, v in avg_errors.items()}
        
        # Normalize to sum to 1
        total_inverse = sum(inverse_errors.values())
        if total_inverse > 0:
            for measure_name in inverse_errors:
                self.weights[measure_name] = inverse_errors[measure_name] / total_inverse
        
        self.logger.info(
            f"Adaptive weights updated: "
            f"ATR14={self.weights.get('atr_short', 0):.2f}, "
            f"ATR50={self.weights.get('atr_long', 0):.2f}, "
            f"StdDev={self.weights.get('std', 0):.2f}, "
            f"Parkinson={self.weights.get('parkinson', 0):.2f}, "
            f"GK={self.weights.get('garman_klass', 0):.2f}"
        )
    
    def get_regime_adjusted_volatility(self, data, regime):
        """
        Get volatility estimate adjusted for current regime
        
        Different regimes favor different volatility measures:
        - SIDEWAYS: Favor short-term ATR (responsive)
        - TRENDING: Favor Parkinson/GK (range-based, good for trends)
        - STRONG_TREND: Favor long-term ATR (stable baseline)
        
        data: DataFrame with OHLC and indicators
        regime: current market regime string
        Returns: adjusted volatility estimate
        """
        ensemble_vol, measures = self.get_adaptive_volatility(data, regime=regime)
        
        # Regime-specific adjustments
        if regime in ['SIDEWAYS']:
            # Favor short-term ATR for quick response
            if 'atr_short' in measures and not pd.isna(measures['atr_short']):
                adjusted = ensemble_vol * 0.7 + measures['atr_short'] * 0.3
                self.logger.debug(f"SIDEWAYS regime: boosting ATR-14 weight, adjusted={adjusted:.2f}")
                return adjusted
        
        elif regime in ['TRENDING', 'MILD_TREND']:
            # Favor range-based measures (Parkinson/GK) for trend markets
            range_vol = 0
            count = 0
            for m in ['parkinson', 'garman_klass']:
                if m in measures and not pd.isna(measures[m]):
                    range_vol += measures[m]
                    count += 1
            
            if count > 0:
                range_vol /= count
                adjusted = ensemble_vol * 0.6 + range_vol * 0.4
                self.logger.debug(f"TRENDING regime: boosting range measures, adjusted={adjusted:.2f}")
                return adjusted
        
        elif regime in ['STRONG_TREND', 'PENDING_BREAKOUT']:
            # Use longer-term ATR for stability during high volatility
            if 'atr_long' in measures and not pd.isna(measures['atr_long']):
                adjusted = ensemble_vol * 0.5 + measures['atr_long'] * 0.5
                self.logger.debug(f"STRONG_TREND regime: boosting ATR-50 weight, adjusted={adjusted:.2f}")
                return adjusted
        
        return ensemble_vol


# Singleton instance for VolatilityEnsemble
_volatility_ensemble = None

def get_volatility_ensemble(online_learning_engine=None):
    """Get or create VolatilityEnsemble singleton
    
    online_learning_engine: OnlineLearningEngine instance (optional)
    If singleton exists but has no online_engine and one is provided, update it.
    """
    global _volatility_ensemble
    if _volatility_ensemble is None:
        _volatility_ensemble = VolatilityEnsemble(online_learning_engine=online_learning_engine)
    elif online_learning_engine is not None and _volatility_ensemble.online_engine is None:
        # Update existing singleton with online engine (late injection)
        _volatility_ensemble.online_engine = online_learning_engine
    return _volatility_ensemble


# =============================================================================
# FACTORY FUNCTION - Returns correct predictor based on config
# =============================================================================
def get_ml_predictor(online_learning_engine=None):
    """
    Factory function to get the correct ML predictor based on config.
    
    Returns MLRegimePredictorV2 if ML_MODEL_VERSION == "V2" and LightGBM is available,
    otherwise returns MLRegimePredictor (V1).
    
    online_learning_engine: OnlineLearningEngine instance (optional)
    """
    version = getattr(config, 'ML_MODEL_VERSION', 'V1')
    
    if version == "V2":
        try:
            from ml_regime_v2 import MLRegimePredictorV2
            logger.info("Using ML Model V2 (LightGBM)")
            return MLRegimePredictorV2(online_learning_engine=online_learning_engine)
        except ImportError as e:
            logger.warning(f"Cannot load V2 ({e}), falling back to V1 (RandomForest)")
            return MLRegimePredictor(online_learning_engine=online_learning_engine)
    else:
        logger.info("Using ML Model V1 (RandomForest)")
        return MLRegimePredictor(online_learning_engine=online_learning_engine)

class MLRegimePredictor:
    """
    ML-based regime predictor for dynamic grid parameter tuning
    
    Predicts:
    1. Next 4-hour ATR (volatility forecast)
    2. Market regime (TRENDING vs SIDEWAYS)
    
    Outputs:
    - Dynamic Grid_Step (based on predicted volatility)
    - Dynamic Take_Profit (based on regime)
    """
    
    # Model Drift Detection thresholds
    DRIFT_RATIO_WARNING = 2.0   # Warn if actual ATR > 2x predicted
    DRIFT_RATIO_CRITICAL = 3.0  # Critical drift - use fallback
    DRIFT_HISTORY_SIZE = 20     # Number of predictions to track for drift detection
    
    def __init__(self, online_learning_engine=None):
        """Initialize ML Regime Predictor
        
        online_learning_engine: OnlineLearningEngine instance (optional)
        """
        self.logger = logger
        self.model = None
        self.scaler = StandardScaler()
        self.baseline_atr = config.BASELINE_ATR
        self.is_trained = False
        
        # Online learning integration
        self.online_engine = online_learning_engine
        
        # Model quality indicator (GOOD, WEAK, POOR, UNUSABLE)
        self.model_quality = 'UNKNOWN'
        
        # Regime hysteresis state
        self.last_regime = 'SIDEWAYS'  # Track last regime to prevent oscillation
        
        # Regime debounce: prevent rapid regime switching (max 1 change per N minutes)
        self._regime_change_time = None    # When the last regime change happened
        self._regime_hold_minutes = getattr(config, 'REGIME_DEBOUNCE_MINUTES', 2)  # Configurable debounce
        self._regime_change_count = 0      # Track changes for logging
        self._regime_change_hour = None    # Track hourly regime changes
        
        # Model Drift Detection - track prediction accuracy
        self.prediction_history = []  # List of (predicted_atr, actual_atr) tuples
        self.drift_detected = False
        self.drift_count = 0
        self._last_drift_ratio = 1.0  # Track last drift ratio for kill switch
        
        # Last volatility component predictions (Extension 4 feedback fix)
        self._last_vol_components = None
        
        # Feature columns - SIMPLIFIED (removed time-based features that cause overfitting)
        # Time features (hour_sin, dow_sin) cause train/test mismatch in time series split
        self.feature_columns = [
            'atr_ratio',
            'rsi_momentum',
            'price_vs_ema',
            'range_ratio',
            'volume_ratio'
        ]
        
        # Volatility Ensemble (pass online engine)
        self.volatility_ensemble = VolatilityEnsemble(online_learning_engine=online_learning_engine)
        
        # Load existing model if available
        self.load_model()
    
    # ========================================
    # MODEL TRAINING
    # ========================================
    
    def train_model(self, historical_data, target_column='atr_future'):
        """
        Train ML model on historical data
        
        Process:
        1. Create features from historical data
        2. Create target: next 4-hour ATR
        3. Train Random Forest/XGBoost model
        4. Save model and scaler
        
        historical_data: DataFrame with OHLCV data
        target_column: name of target variable to predict
        Returns: training metrics (MSE, R2)
        """
        self.logger.info("Starting model training...")
        
        # Calculate all indicators and features
        df = DataProvider.calculate_all_indicators(historical_data.copy())
        df = DataProvider.create_ml_features(df)
        
        # =====================================================================
        # SIMPLIFIED TARGET: Predict current ATR from other features
        # Instead of predicting future ATR (very hard, leads to overfitting),
        # we predict CURRENT ATR from market structure features.
        # This is useful for: detecting ATR regime changes, validating ATR values
        # =====================================================================
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        df['atr_target'] = df[atr_col]
        
        # Drop rows with NaN
        df = df.dropna()
        
        if len(df) < config.MIN_TRAINING_SAMPLES:
            raise ValueError(
                f"Insufficient training data: {len(df)} rows "
                f"(minimum required: {config.MIN_TRAINING_SAMPLES})"
            )
        
        # =====================================================================
        # USE SIMPLER FEATURES - Remove time-based features that cause overfitting
        # Time features (hour_sin, dow_sin) cause train/test mismatch in time series
        # =====================================================================
        available_features = [f for f in self.feature_columns if f in df.columns]
        
        # Prepare features and target
        X = df[available_features]
        y = df['atr_target']
        
        # Train-test split - use shuffle=True for better generalization
        # Since we're predicting current ATR (not future), shuffling is OK
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, shuffle=True, random_state=42
        )
        
        # Scale features
        X_train_scaled = self.scaler.fit_transform(X_train)
        X_test_scaled = self.scaler.transform(X_test)
        
        # Train model with ANTI-OVERFITTING settings (AGGRESSIVE)
        if config.ML_MODEL_TYPE == "RandomForest":
            from sklearn.ensemble import RandomForestRegressor
            self.model = RandomForestRegressor(
                n_estimators=30,       # Reduced from 50 - less trees = less overfitting
                max_depth=4,           # CRITICAL: Reduced from 6 - shallower trees
                min_samples_split=100, # Increased from 50 - require more samples to split
                min_samples_leaf=50,   # Increased from 20 - larger leaves
                max_features=0.5,      # Use only 50% of features per tree
                bootstrap=True,
                oob_score=True,        # Enable out-of-bag scoring for validation
                random_state=42,
                n_jobs=-1
            )
        elif config.ML_MODEL_TYPE == "XGBoost":
            try:
                import xgboost as xgb
                self.model = xgb.XGBRegressor(
                    n_estimators=30,       # Reduced from 50
                    max_depth=3,           # Reduced from 4 - very shallow
                    learning_rate=0.03,    # Reduced from 0.05 - slower learning
                    min_child_weight=20,   # Increased from 10 - more regularization
                    subsample=0.6,         # Reduced from 0.8 - more randomness
                    colsample_bytree=0.6,  # Reduced from 0.8
                    reg_alpha=0.5,         # Increased L1 regularization
                    reg_lambda=2.0,        # Increased L2 regularization
                    gamma=0.1,             # Added minimum loss reduction
                    random_state=42,
                    n_jobs=-1
                )
            except ImportError:
                self.logger.warning("XGBoost not installed, falling back to RandomForest")
                from sklearn.ensemble import RandomForestRegressor
                self.model = RandomForestRegressor(
                    n_estimators=30,
                    max_depth=4,
                    min_samples_split=100,
                    min_samples_leaf=50,
                    max_features=0.5,
                    random_state=42,
                    n_jobs=-1
                )
        
        self.logger.info(f"Training {config.ML_MODEL_TYPE} model...")
        self.model.fit(X_train_scaled, y_train)
        
        # Evaluate
        y_pred_train = self.model.predict(X_train_scaled)
        y_pred_test = self.model.predict(X_test_scaled)
        
        train_mse = mean_squared_error(y_train, y_pred_train)
        test_mse = mean_squared_error(y_test, y_pred_test)
        train_r2 = r2_score(y_train, y_pred_train)
        test_r2 = r2_score(y_test, y_pred_test)
        
        # Check OOB score if available (RandomForest with bootstrap=True)
        oob_r2 = None
        if hasattr(self.model, 'oob_score_'):
            oob_r2 = self.model.oob_score_
            self.logger.info(f"OOB R^2 Score: {oob_r2:.4f} (best validation estimate)")
        
        self.logger.info(f"Training MSE: {train_mse:.4f}, R^2: {train_r2:.4f}")
        self.logger.info(f"Testing MSE: {test_mse:.4f}, R^2: {test_r2:.4f}")
        
        # =====================================================================
        # OVERFITTING DETECTION (IMPROVED)
        # Use OOB score if available, otherwise use test score
        # =====================================================================
        validation_r2 = oob_r2 if oob_r2 is not None else test_r2
        overfitting_ratio = train_r2 / max(validation_r2, 0.001) if validation_r2 > 0 else float('inf')
        is_overfitting = validation_r2 < 0 or overfitting_ratio > 3.0 or (train_r2 > 0.5 and test_r2 < 0.1)
        
        # Flag to indicate model quality
        self.model_quality = 'GOOD'
        
        if is_overfitting:
            self.logger.warning(
                f"OVERFITTING DETECTED: Train R²={train_r2:.4f} vs Test R²={test_r2:.4f}. "
                f"Ratio={overfitting_ratio:.2f}. Model may not generalize well."
            )
            self.model_quality = 'POOR'
            
            # Use simpler fallback prediction: just predict median ATR
            if test_r2 < -0.5:
                self.logger.warning(
                    "Severe overfitting (Test R² < -0.5). Model predictions may be unreliable. "
                    "Fallback to baseline ATR will be used for predictions."
                )
                self.model_quality = 'UNUSABLE'
        elif test_r2 < 0.1:
            self.logger.info("Model has low predictive power but not overfitting. Using cautiously.")
            self.model_quality = 'WEAK'
        
        # Calculate baseline ATR from training data
        self.baseline_atr = y_train.median()
        self.logger.info(f"Baseline ATR: {self.baseline_atr:.2f}")
        
        # Feature importance
        if hasattr(self.model, 'feature_importances_'):
            feature_importance = pd.DataFrame({
                'feature': self.feature_columns,
                'importance': self.model.feature_importances_
            }).sort_values('importance', ascending=False)
            self.logger.info(f"\nFeature Importance:\n{feature_importance}")
        
        self.is_trained = True
        
        # Save model
        self.save_model()
        
        return {
            'train_mse': train_mse,
            'test_mse': test_mse,
            'train_r2': train_r2,
            'test_r2': test_r2,
            'oob_r2': oob_r2,
            'baseline_atr': self.baseline_atr,
            'model_quality': self.model_quality
        }
    
    # ========================================
    # PREDICTION
    # ========================================
    
    def detect_model_drift(self, predicted_atr, actual_atr):
        """
        Detect Model Drift by comparing predicted vs actual ATR
        
        Model Drift occurs when:
        - The model was trained on historical data with different volatility patterns
        - Market conditions have changed significantly since training
        - The prediction error exceeds threshold repeatedly
        
        predicted_atr: ATR predicted by the model
        actual_atr: Current actual ATR from market data
        Returns: (is_drifted: bool, drift_ratio: float, should_use_fallback: bool)
        """
        if predicted_atr <= 0:
            return False, 1.0, False
        
        drift_ratio = actual_atr / predicted_atr
        
        # Track last drift ratio for kill switch
        self._last_drift_ratio = drift_ratio
        
        # Track prediction history
        self.prediction_history.append((predicted_atr, actual_atr, drift_ratio))
        if len(self.prediction_history) > self.DRIFT_HISTORY_SIZE:
            self.prediction_history.pop(0)
        
        # Check for critical drift (immediate fallback)
        if drift_ratio >= self.DRIFT_RATIO_CRITICAL:
            self.drift_count += 1
            self.logger.warning(
                f"CRITICAL MODEL DRIFT: Actual ATR ({actual_atr:.2f}) is {drift_ratio:.1f}x "
                f"predicted ATR ({predicted_atr:.2f}). Drift count: {self.drift_count}"
            )
            self.drift_detected = True
            return True, drift_ratio, True  # Use fallback
        
        # Check for warning drift
        if drift_ratio >= self.DRIFT_RATIO_WARNING:
            self.drift_count += 1
            self.logger.warning(
                f"MODEL DRIFT WARNING: Actual ATR ({actual_atr:.2f}) is {drift_ratio:.1f}x "
                f"predicted ATR ({predicted_atr:.2f}). Consider retraining model."
            )
            
            # If drift persists for multiple predictions, use fallback
            if self.drift_count >= 5:
                self.logger.error(
                    f"PERSISTENT MODEL DRIFT: {self.drift_count} consecutive drift warnings. "
                    f"Switching to fallback (actual ATR) until model is retrained."
                )
                self.drift_detected = True
                return True, drift_ratio, True
            
            return True, drift_ratio, False
        
        # No drift - reset counter
        if self.drift_count > 0:
            self.drift_count = max(0, self.drift_count - 1)  # Gradual reset
        
        if self.drift_detected and self.drift_count == 0:
            self.logger.info("Model drift resolved. Resuming normal predictions.")
            self.drift_detected = False
        
        return False, drift_ratio, False
    
    def get_drift_statistics(self):
        """
        Get statistics about model drift detection
        
        Returns: dict with drift stats
        """
        if not self.prediction_history:
            return {
                'total_predictions': 0,
                'drift_detected': self.drift_detected,
                'drift_count': self.drift_count,
                'avg_drift_ratio': 1.0,
                'max_drift_ratio': 1.0,
                'recent_accuracy': 'N/A'
            }
        
        ratios = [r[2] for r in self.prediction_history]
        avg_ratio = sum(ratios) / len(ratios)
        max_ratio = max(ratios)
        
        # Calculate accuracy (predictions within 50% of actual)
        accurate_count = sum(1 for r in ratios if 0.5 <= r <= 1.5)
        accuracy = accurate_count / len(ratios) * 100
        
        return {
            'total_predictions': len(self.prediction_history),
            'drift_detected': self.drift_detected,
            'drift_count': self.drift_count,
            'avg_drift_ratio': avg_ratio,
            'max_drift_ratio': max_ratio,
            'recent_accuracy': f"{accuracy:.1f}%"
        }
    
    def reset_drift_state(self):
        """Reset drift detection state (call after model retraining)"""
        self.prediction_history = []
        self.drift_detected = False
        self.drift_count = 0
        self._last_drift_ratio = 1.0
        self.logger.info("Model drift state reset after retraining")
    
    def should_halt_trading(self) -> tuple:
        """
        Check if trading should be halted due to critical model drift
        
        This is the Kill Switch mechanism that halts new position opening
        when the model's predictions are dangerously inaccurate.
        
        Returns: (should_halt: bool, reason: str)
        """
        if not getattr(config, 'DRIFT_KILL_SWITCH_ENABLED', True):
            return False, ""
        
        # Check consecutive drift count
        drift_threshold = getattr(config, 'DRIFT_CONSECUTIVE_WARNINGS', 3)
        if self.drift_count >= drift_threshold:
            return True, f"Consecutive drift warnings: {self.drift_count}"
        
        # Check if last drift was critical
        kill_threshold = getattr(config, 'DRIFT_KILL_SWITCH_THRESHOLD', 3.0)
        if self.drift_detected and self._last_drift_ratio >= kill_threshold:
            return True, f"Critical drift ratio: {self._last_drift_ratio:.1f}x"
        
        return False, ""
    
    def predict_volatility(self, features, current_data=None):
        """
        Predict volatility using Volatility Ensemble (preferred) or ML model (fallback)
        
        NEW: Uses VolatilityEnsemble by default which combines multiple volatility
        measures (ATR-14, ATR-50, StdDev, Parkinson, Garman-Klass) for more robust
        estimation without the circular prediction problem of ML.
        
        Also stores individual component values in self._last_vol_components
        so that get_dynamic_grid_params can forward them for online learning feedback.
        
        features: dict or DataFrame row with feature values
        current_data: DataFrame with current market data
        Returns: predicted ATR value
        """
        # Reset last component cache
        self._last_vol_components = None

        # =====================================================================
        # VOLATILITY ENSEMBLE (PREFERRED METHOD)
        # Replaces unreliable ML prediction (R2=0.11) with ensemble of proven measures
        # =====================================================================
        ensemble_enabled = getattr(config, 'VOLATILITY_ENSEMBLE_ENABLED', True)
        fallback_only = getattr(config, 'VOLATILITY_ENSEMBLE_FALLBACK_ONLY', False)
        
        # Get actual ATR for reference
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        actual_atr = None
        if current_data is not None and isinstance(current_data, pd.DataFrame):
            if atr_col in current_data.columns:
                actual_atr = current_data[atr_col].iloc[-1]
        
        # Use ensemble if enabled and not in fallback-only mode
        if ensemble_enabled and not fallback_only and current_data is not None:
            try:
                vol_ensemble = get_volatility_ensemble()
                
                # Get regime for regime-adjusted volatility
                regime = self.last_regime  # Use cached regime to avoid circular call
                
                # Get ensemble volatility estimate
                ensemble_atr = vol_ensemble.get_regime_adjusted_volatility(current_data, regime)
                
                # Store individual component values for online learning feedback (Extension 4)
                measures = vol_ensemble.get_all_volatility_measures(current_data)
                self._last_vol_components = [
                    float(measures.get('atr_short', 0) or 0),
                    float(measures.get('atr_long', 0) or 0),
                    float(measures.get('std', 0) or 0),
                    float(measures.get('parkinson', 0) or 0),
                    float(measures.get('garman_klass', 0) or 0),
                ]
                
                # Record prediction for adaptive weight learning
                if actual_atr is not None and not pd.isna(actual_atr):
                    vol_ensemble.record_prediction(measures, actual_atr)
                
                self.logger.info(
                    f"VOLATILITY ENSEMBLE: Using ensemble ATR ({ensemble_atr:.2f}) "
                    f"instead of ML prediction"
                )
                return ensemble_atr
                
            except Exception as e:
                self.logger.warning(f"Volatility Ensemble failed ({e}), falling back to ML")
        
        # =====================================================================
        # ML FALLBACK (original method)
        # Used when ensemble is disabled or fails
        # =====================================================================
        if not self.is_trained:
            # If ML not trained, try ensemble as last resort
            if ensemble_enabled and current_data is not None:
                try:
                    vol_ensemble = get_volatility_ensemble()
                    ensemble_atr, _ = vol_ensemble.get_adaptive_volatility(current_data)
                    self.logger.warning(f"Model not trained, using ensemble ATR ({ensemble_atr:.2f})")
                    return ensemble_atr
                except:
                    pass
            self.logger.warning("Model not trained and ensemble failed, using baseline ATR")
            return self.baseline_atr
        
        # MODEL QUALITY CHECK: If model is UNUSABLE or POOR, prefer ensemble or actual ATR
        if self.model_quality in ['UNUSABLE', 'POOR']:
            # Try ensemble first
            if ensemble_enabled and current_data is not None:
                try:
                    vol_ensemble = get_volatility_ensemble()
                    ensemble_atr, _ = vol_ensemble.get_adaptive_volatility(current_data)
                    self.logger.info(
                        f"MODEL QUALITY {self.model_quality}: Using ensemble ATR ({ensemble_atr:.2f})"
                    )
                    return ensemble_atr
                except:
                    pass
            
            # Fallback to actual ATR
            if actual_atr is not None and not pd.isna(actual_atr):
                self.logger.debug(f"Using actual ATR ({actual_atr:.2f}) due to {self.model_quality} model")
                return actual_atr
            return self.baseline_atr
        
        # Convert features to DataFrame if dict
        if isinstance(features, dict):
            features = pd.DataFrame([features])
        
        # Ensure all required features are present
        missing_features = set(self.feature_columns) - set(features.columns)
        if missing_features:
            # Try ensemble as fallback
            if ensemble_enabled and current_data is not None:
                try:
                    vol_ensemble = get_volatility_ensemble()
                    ensemble_atr, _ = vol_ensemble.get_adaptive_volatility(current_data)
                    return ensemble_atr
                except:
                    pass
            raise ValueError(f"Missing features: {missing_features}")
        
        # Select and order features
        X = features[self.feature_columns]
        
        # Scale features
        X_scaled = self.scaler.transform(X)
        
        # Predict
        predicted_atr = self.model.predict(X_scaled)[0]
        
        # Check for Model Drift if we have actual ATR
        if actual_atr is not None and not pd.isna(actual_atr):
            is_drifted, drift_ratio, use_fallback = self.detect_model_drift(predicted_atr, actual_atr)
            
            if use_fallback:
                # Try ensemble first, then actual ATR
                if ensemble_enabled and current_data is not None:
                    try:
                        vol_ensemble = get_volatility_ensemble()
                        ensemble_atr, _ = vol_ensemble.get_adaptive_volatility(current_data)
                        self.logger.warning(
                            f"MODEL DRIFT: Using ensemble ATR ({ensemble_atr:.2f}) "
                            f"instead of drifted ML prediction ({predicted_atr:.2f})"
                        )
                        return ensemble_atr
                    except:
                        pass
                
                # Fallback to actual ATR
                fallback_atr = min(actual_atr, predicted_atr * 3)
                self.logger.warning(
                    f"MODEL DRIFT FALLBACK: Using actual ATR ({fallback_atr:.2f})"
                )
                return fallback_atr
            elif is_drifted:
                # Blend predicted and actual for partial drift
                blend_factor = min(drift_ratio / self.DRIFT_RATIO_CRITICAL, 0.7)
                blended_atr = predicted_atr * (1 - blend_factor) + actual_atr * blend_factor
                self.logger.info(
                    f"MODEL DRIFT BLEND: Using blended ATR ({blended_atr:.2f}) "
                    f"[{(1-blend_factor)*100:.0f}% predicted + {blend_factor*100:.0f}% actual]"
                )
                return blended_atr
        
        return predicted_atr
    
    def check_fast_regime(self, data):
        """
        Fast regime check using only fast indicators (lightweight).
        Returns critical regime if detected, else None.
        Used for quick checks between full ML updates (every 30s).
        
        Only returns STRONG_TREND or PENDING_BREAKOUT — critical regimes
        that require immediate response. Normal regime transitions wait
        for the full update cycle.
        """
        try:
            fast_adx_period = getattr(config, 'FAST_ADX_PERIOD', 7)
            fast_adx_col = f'adx_{fast_adx_period}'
            momentum_period = getattr(config, 'MOMENTUM_PERIOD', 5)
            momentum_col = f'momentum_{momentum_period}'
            bb_squeeze_col = 'bb_squeeze'
            
            if isinstance(data, pd.DataFrame):
                fast_adx = data[fast_adx_col].iloc[-1] if fast_adx_col in data.columns else None
                momentum = data[momentum_col].iloc[-1] if momentum_col in data.columns else 0
                bb_squeeze = data[bb_squeeze_col].iloc[-1] if bb_squeeze_col in data.columns else False
            else:
                fast_adx = data.get(fast_adx_col)
                momentum = data.get(momentum_col, 0)
                bb_squeeze = data.get(bb_squeeze_col, False)
            
            if fast_adx is None or pd.isna(fast_adx):
                return None
            if pd.isna(momentum):
                momentum = 0
            
            # STRONG_TREND: fast_adx >= 40 or extreme momentum (>= 0.8%)
            if fast_adx >= 40 or abs(momentum) >= 0.8:
                self.logger.info(
                    f"[FAST REGIME] STRONG_TREND detected: Fast_ADX={fast_adx:.1f}, "
                    f"Momentum={momentum:.2f}%"
                )
                return 'STRONG_TREND'
            
            # PENDING_BREAKOUT: Bollinger squeeze detected — only when no strong trend
            if bb_squeeze and fast_adx < config.REGIME_ADX_MILD_TREND_MAX:
                self.logger.info(
                    f"[FAST REGIME] PENDING_BREAKOUT detected: BB Squeeze, "
                    f"Fast_ADX={fast_adx:.1f} (< {config.REGIME_ADX_MILD_TREND_MAX}, no trend)"
                )
                return 'PENDING_BREAKOUT'
            
            return None  # No critical regime change
            
        except Exception as e:
            self.logger.debug(f"Fast regime check error: {e}")
            return None
    
    def classify_regime(self, data):
        """
        Enhanced Regime Classification with FAST TREND DETECTION + DEBOUNCE
        
        Uses dual-speed detection:
        - Fast indicators (ADX-7, EMA cross, momentum) for quick response
        - Standard indicators (ADX-14, Hurst) for confirmation
        
        DEBOUNCE: Prevents regime changes more than once per 2 minutes
        to avoid whipsawing between TRENDING/SIDEWAYS/MILD_TREND.
        Exception: STRONG_TREND and PENDING_BREAKOUT always take effect immediately.
        
        Regimes:
        - SIDEWAYS: ADX < 20, Hurst < 0.5 (Best for grid)
        - MILD_TREND: ADX 20-25 (Grid with wider spacing)
        - TRENDING: ADX 25-40, Hurst > 0.5 (Trend following only)
        - STRONG_TREND: ADX > 40, Hurst > 0.55 (PAUSE grid)
        - PENDING_BREAKOUT: Bollinger Squeeze detected (PAUSE grid)
        
        data: DataFrame with ADX, DI, Hurst, BB indicators
        Returns: regime string
        """
        # Compute the raw regime
        raw_regime = self._compute_raw_regime(data)
        
        # DEBOUNCE: Prevent rapid regime switching
        from datetime import datetime
        now = datetime.now()
        
        # Track hourly regime changes for diagnostics
        current_hour = now.hour
        if self._regime_change_hour != current_hour:
            if self._regime_change_count > 0:
                self.logger.info(
                    f"REGIME CHANGES last hour: {self._regime_change_count} changes"
                )
            self._regime_change_hour = current_hour
            self._regime_change_count = 0
        
        # If regime hasn't changed, no debounce needed
        if raw_regime == self.last_regime:
            return raw_regime
        
        # CRITICAL regimes: reduced debounce (60s) instead of bypass
        # STRONG_TREND was bypassing debounce entirely, causing regime flapping
        critical_regimes = ['STRONG_TREND', 'PENDING_BREAKOUT']
        if raw_regime in critical_regimes:
            # Apply reduced debounce (60s) instead of zero debounce
            if self._regime_change_time is not None:
                elapsed = (now - self._regime_change_time).total_seconds()
                critical_hold_seconds = 60  # 60s reduced debounce for critical regimes
                if elapsed < critical_hold_seconds:
                    self.logger.debug(
                        f"REGIME DEBOUNCE (critical): Suppressed {self.last_regime} -> {raw_regime} "
                        f"({elapsed:.0f}s < {critical_hold_seconds}s hold)"
                    )
                    return self.last_regime
            
            self.logger.warning(
                f"REGIME CHANGE (critical): {self.last_regime} -> {raw_regime} [60s debounce passed]"
            )
            self.last_regime = raw_regime
            self._regime_change_time = now
            self._regime_change_count += 1
            return raw_regime
        
        # Non-critical regime change: apply debounce
        if self._regime_change_time is not None:
            elapsed = (now - self._regime_change_time).total_seconds()
            hold_seconds = self._regime_hold_minutes * 60
            
            if elapsed < hold_seconds:
                # Still in hold period - keep previous regime
                self.logger.debug(
                    f"REGIME DEBOUNCE: Suppressed {self.last_regime} -> {raw_regime} "
                    f"({elapsed:.0f}s < {hold_seconds}s hold)"
                )
                return self.last_regime
        
        # Debounce passed - allow regime change
        self.logger.info(
            f"REGIME CHANGE: {self.last_regime} -> {raw_regime}"
        )
        self.last_regime = raw_regime
        self._regime_change_time = now
        self._regime_change_count += 1
        return raw_regime
    
    def _compute_raw_regime(self, data):
        """
        Internal: Compute raw regime without debounce.
        See classify_regime() for the debounced version.
        """
        # Standard ADX columns
        adx_col = f'adx_{config.FEATURE_ADX_PERIOD}'
        plus_di_col = f'plus_di_{config.FEATURE_ADX_PERIOD}'
        minus_di_col = f'minus_di_{config.FEATURE_ADX_PERIOD}'
        hurst_col = f'hurst_{config.HURST_WINDOW}'
        bb_squeeze_col = 'bb_squeeze'
        
        # Fast ADX columns (NEW)
        fast_adx_period = getattr(config, 'FAST_ADX_PERIOD', 7)
        fast_adx_col = f'adx_{fast_adx_period}'
        fast_plus_di_col = f'plus_di_{fast_adx_period}'
        fast_minus_di_col = f'minus_di_{fast_adx_period}'
        
        # Momentum columns (NEW)
        momentum_period = getattr(config, 'MOMENTUM_PERIOD', 5)
        momentum_col = f'momentum_{momentum_period}'
        ema_sep_col = 'ema_separation'
        
        # Get latest values
        if isinstance(data, pd.DataFrame):
            adx = data[adx_col].iloc[-1]
            plus_di = data[plus_di_col].iloc[-1]
            minus_di = data[minus_di_col].iloc[-1]
            hurst = data[hurst_col].iloc[-1] if hurst_col in data.columns else 0.5
            bb_squeeze = data[bb_squeeze_col].iloc[-1] if bb_squeeze_col in data.columns else False
            
            # Fast indicators (NEW)
            fast_adx = data[fast_adx_col].iloc[-1] if fast_adx_col in data.columns else adx
            fast_plus_di = data[fast_plus_di_col].iloc[-1] if fast_plus_di_col in data.columns else plus_di
            fast_minus_di = data[fast_minus_di_col].iloc[-1] if fast_minus_di_col in data.columns else minus_di
            momentum = data[momentum_col].iloc[-1] if momentum_col in data.columns else 0
            ema_separation = data[ema_sep_col].iloc[-1] if ema_sep_col in data.columns else 0
        else:
            adx = data.get(adx_col)
            plus_di = data.get(plus_di_col)
            minus_di = data.get(minus_di_col)
            hurst = data.get(hurst_col, 0.5)
            bb_squeeze = data.get(bb_squeeze_col, False)
            fast_adx = data.get(fast_adx_col, adx)
            fast_plus_di = data.get(fast_plus_di_col, plus_di)
            fast_minus_di = data.get(fast_minus_di_col, minus_di)
            momentum = data.get(momentum_col, 0)
            ema_separation = data.get(ema_sep_col, 0)
        
        # Check for NaN
        if pd.isna(adx):
            self.logger.warning("ADX value is NaN, defaulting to SIDEWAYS")
            return 'SIDEWAYS'
        
        # Handle NaN for fast indicators
        if pd.isna(fast_adx):
            fast_adx = adx
        if pd.isna(momentum):
            momentum = 0
        if pd.isna(ema_separation):
            ema_separation = 0
        
        # Get trend direction from BOTH standard and fast DI
        di_diff = abs(plus_di - minus_di) if not pd.isna(plus_di) and not pd.isna(minus_di) else 0
        fast_di_diff = abs(fast_plus_di - fast_minus_di) if not pd.isna(fast_plus_di) and not pd.isna(fast_minus_di) else 0
        trend_direction = 'BULLISH' if plus_di > minus_di else 'BEARISH'
        fast_trend_direction = 'BULLISH' if fast_plus_di > fast_minus_di else 'BEARISH'
        
        # =====================================================================
        # FAST TREND DETECTION (NEW) - Responds to trend within 5-10 bars
        # =====================================================================
        momentum_threshold = getattr(config, 'MOMENTUM_THRESHOLD', 0.3)
        ema_sep_threshold = getattr(config, 'EMA_SEPARATION_THRESHOLD', 0.15)
        
        # Fast trend signals
        fast_trend_signals = 0
        if fast_adx >= 22:  # Fast ADX showing clear directional movement (above SIDEWAYS zone)
            fast_trend_signals += 1
        if abs(momentum) >= momentum_threshold:  # Strong price momentum
            fast_trend_signals += 1
        if abs(ema_separation) >= ema_sep_threshold:  # EMAs separating
            fast_trend_signals += 1
        if fast_di_diff >= 8:  # Fast DI showing clear direction
            fast_trend_signals += 1
        
        # EARLY TREND WARNING: If 4/4 fast signals, upgrade regime immediately
        if fast_trend_signals >= 4 and self.last_regime == 'SIDEWAYS':
            self.logger.warning(
                f"FAST TREND DETECTION: {fast_trend_signals}/4 signals! "
                f"Fast_ADX={fast_adx:.1f}, Momentum={momentum:.2f}%, "
                f"EMA_Sep={ema_separation:.3f}%, Fast_DI_Diff={fast_di_diff:.1f} "
                f"-> Early upgrade to MILD_TREND"
            )
            return 'MILD_TREND'
        
        # =====================================================================
        # FAST STRONG TREND DETECTION (NEW)
        # If fast_adx >= 40 OR (momentum + ema_sep both strong), upgrade immediately
        # =====================================================================
        if fast_adx >= 40 or (abs(momentum) >= momentum_threshold * 2 and abs(ema_separation) >= ema_sep_threshold * 2):
            if not pd.isna(hurst) and hurst >= config.HURST_TRENDING_MIN:
                self.logger.warning(
                    f"FAST STRONG TREND: Fast_ADX={fast_adx:.1f}, Momentum={momentum:.2f}%, "
                    f"Hurst={hurst:.3f}, Direction={fast_trend_direction} -> STRONG_TREND"
                )
                return 'STRONG_TREND'
            else:
                self.logger.warning(
                    f"FAST TREND: Fast_ADX={fast_adx:.1f}, Momentum={momentum:.2f}% "
                    f"-> TRENDING"
                )
                return 'TRENDING'

        # BOLLINGER SQUEEZE — Only check when no strong trend (ADX < 25)
        # When ADX is high, trend dominates and BB Squeeze is irrelevant
        if bb_squeeze and adx < config.REGIME_ADX_MILD_TREND_MAX:
            self.logger.warning(
                f"Bollinger Squeeze detected! ADX={adx:.1f} (< {config.REGIME_ADX_MILD_TREND_MAX}, no trend). "
                f"Hurst={hurst:.3f} -> PENDING_BREAKOUT"
            )
            return 'PENDING_BREAKOUT'

        # CRITICAL: Strong trend (standard) = very dangerous for counter-trend grid -> PAUSE
        if adx >= config.REGIME_ADX_STRONG_TREND_MIN:
            if not pd.isna(hurst) and hurst >= config.HURST_TRENDING_MIN:
                self.logger.warning(
                    f"STRONG TREND detected! ADX={adx:.1f}, Hurst={hurst:.3f}, "
                    f"Direction={trend_direction} -> STRONG_TREND (PAUSE GRID)"
                )
                return 'STRONG_TREND'
            else:
                self.logger.warning(
                    f"High ADX ({adx:.1f}) but Hurst unclear ({hurst:.3f}) -> TRENDING"
                )
                return 'TRENDING'
        
        # Normal trending (25-40) - use standard ADX-14 only
        if adx >= config.REGIME_ADX_MILD_TREND_MAX and di_diff > config.REGIME_DI_DIFF_THRESHOLD:
            if not pd.isna(hurst) and hurst >= config.HURST_TRENDING_MIN:
                self.logger.info(
                    f"TRENDING market: ADX={adx:.1f}, Hurst={hurst:.3f}, "
                    f"Direction={trend_direction} -> TRENDING (trend following only)"
                )
                return 'TRENDING'
            else:
                self.logger.info(
                    f"ADX trending ({adx:.1f}) but Hurst mean-reverting ({hurst:.3f}) "
                    f"-> MILD_TREND (careful grid)"
                )
                return 'MILD_TREND'
        
        # Mild trend (20-25) - standard ADX only
        if adx >= config.REGIME_ADX_SIDEWAYS_MAX:
            self.logger.info(
                f"MILD TREND: ADX={adx:.1f}, Fast_ADX={fast_adx:.1f} "
                f"-> MILD_TREND (grid with caution)"
            )
            return 'MILD_TREND'
        
        # HYSTERESIS: Only switch from MILD_TREND to SIDEWAYS if ADX drops below hysteresis threshold
        # AND fast signals are weak
        if self.last_regime == 'MILD_TREND':
            hysteresis_threshold = getattr(config, 'REGIME_ADX_SIDEWAYS_HYSTERESIS', 18)
            if adx >= hysteresis_threshold:
                self.logger.info(
                    f"HYSTERESIS: ADX={adx:.1f} >= {hysteresis_threshold}, staying in MILD_TREND"
                )
                return 'MILD_TREND'
        
        # Sideways (ADX < 20 or ADX < hysteresis when coming from MILD_TREND) - Best for grid
        if not pd.isna(hurst):
            if hurst <= config.HURST_MEAN_REVERSION_MAX:
                self.logger.info(
                    f"SIDEWAYS (mean-reverting): ADX={adx:.1f}, Fast_ADX={fast_adx:.1f}, "
                    f"Hurst={hurst:.3f} -> SIDEWAYS (IDEAL for grid)"
                )
            else:
                self.logger.info(
                    f"SIDEWAYS but Hurst neutral: ADX={adx:.1f}, Hurst={hurst:.3f} "
                    f"-> SIDEWAYS"
                )
        else:
            self.logger.info(f"SIDEWAYS: ADX={adx:.1f}, Fast_ADX={fast_adx:.1f} -> SIDEWAYS")
        
        return 'SIDEWAYS'
    
    def get_trend_direction(self, data):
        """
        Get current trend direction with FAST detection for trend-following mode
        
        Uses dual-speed detection:
        - Fast DI (period=7) for quick response
        - Standard DI (period=14) for confirmation
        - EMA crossover for additional confirmation
        
        data: DataFrame with DI indicators
        Returns: 'BULLISH' or 'BEARISH'
        """
        plus_di_col = f'plus_di_{config.FEATURE_ADX_PERIOD}'
        minus_di_col = f'minus_di_{config.FEATURE_ADX_PERIOD}'
        
        # Fast DI columns
        fast_adx_period = getattr(config, 'FAST_ADX_PERIOD', 7)
        fast_plus_di_col = f'plus_di_{fast_adx_period}'
        fast_minus_di_col = f'minus_di_{fast_adx_period}'
        
        # EMA separation
        ema_sep_col = 'ema_separation'
        momentum_col = f'momentum_{getattr(config, "MOMENTUM_PERIOD", 5)}'
        
        if isinstance(data, pd.DataFrame):
            plus_di = data[plus_di_col].iloc[-1]
            minus_di = data[minus_di_col].iloc[-1]
            
            # Fast indicators
            fast_plus_di = data[fast_plus_di_col].iloc[-1] if fast_plus_di_col in data.columns else plus_di
            fast_minus_di = data[fast_minus_di_col].iloc[-1] if fast_minus_di_col in data.columns else minus_di
            ema_separation = data[ema_sep_col].iloc[-1] if ema_sep_col in data.columns else 0
            momentum = data[momentum_col].iloc[-1] if momentum_col in data.columns else 0
        else:
            plus_di = data.get(plus_di_col, 0)
            minus_di = data.get(minus_di_col, 0)
            fast_plus_di = data.get(fast_plus_di_col, plus_di)
            fast_minus_di = data.get(fast_minus_di_col, minus_di)
            ema_separation = data.get(ema_sep_col, 0)
            momentum = data.get(momentum_col, 0)
        
        # Handle NaN
        if pd.isna(fast_plus_di):
            fast_plus_di = plus_di
        if pd.isna(fast_minus_di):
            fast_minus_di = minus_di
        if pd.isna(ema_separation):
            ema_separation = 0
        if pd.isna(momentum):
            momentum = 0
        
        # Voting system for trend direction
        bullish_votes = 0
        bearish_votes = 0
        
        # Standard DI vote
        if plus_di > minus_di:
            bullish_votes += 1
        else:
            bearish_votes += 1
        
        # Fast DI vote (weighted 1x — reduced from 2x to prevent whipsaw)
        if fast_plus_di > fast_minus_di:
            bullish_votes += 1
        else:
            bearish_votes += 1
        
        # EMA separation vote
        if ema_separation > 0:
            bullish_votes += 1
        elif ema_separation < 0:
            bearish_votes += 1
        
        # Momentum vote
        if momentum > 0:
            bullish_votes += 1
        elif momentum < 0:
            bearish_votes += 1
        
        new_direction = 'BULLISH' if bullish_votes > bearish_votes else 'BEARISH'
        
        # DIRECTION DEBOUNCE: Prevent rapid direction flipping
        # Require sustained signal before changing direction
        from datetime import datetime as _dt
        _now = _dt.now()
        if not hasattr(self, '_last_direction'):
            self._last_direction = new_direction
            self._direction_change_time = _now
        
        if new_direction != self._last_direction:
            if not hasattr(self, '_direction_change_time') or self._direction_change_time is None:
                self._direction_change_time = _now
            
            elapsed = (_now - self._direction_change_time).total_seconds()
            direction_hold_seconds = 120  # Hold direction for 2 minutes minimum
            
            if elapsed < direction_hold_seconds:
                self.logger.debug(
                    f"DIRECTION DEBOUNCE: Suppressed {self._last_direction} -> {new_direction} "
                    f"({elapsed:.0f}s < {direction_hold_seconds}s hold)"
                )
                return self._last_direction
            
            # Debounce passed — accept new direction
            self.logger.info(
                f"DIRECTION CHANGE: {self._last_direction} -> {new_direction} "
                f"(after {elapsed:.0f}s sustained)"
            )
            self._last_direction = new_direction
            self._direction_change_time = _now
        else:
            self._direction_change_time = _now  # Reset timer when direction confirmed
        
        direction = new_direction
        
        self.logger.debug(
            f"Trend direction: {direction} (Bullish:{bullish_votes} vs Bearish:{bearish_votes}), "
            f"Fast_DI+={fast_plus_di:.1f}, Fast_DI-={fast_minus_di:.1f}, "
            f"EMA_Sep={ema_separation:.3f}%, Momentum={momentum:.2f}%"
        )
        
        return direction

    
    # ========================================
    # DYNAMIC GRID PARAMETERS
    # ========================================
    
    def get_dynamic_grid_params(self, current_data):
        """
        Calculate dynamic grid parameters based on ML predictions and enhanced regime
        
        NOW USING ADAPTIVE PARAMETER ENGINE:
        All parameters are learned from trade history instead of hardcoded config.
        
        Grid Step Scaling Formula:
        GridStep = ATR_predicted × multiplier (regime-dependent)
        
        Regime-specific behavior:
        - SIDEWAYS: Normal grid (ATR × 1.0-1.2)
        - MILD_TREND: Wider grid (ATR × 1.3)
        - TRENDING: Very wide grid for trend following (ATR × 1.5)
        - STRONG_TREND: PAUSE grid (return should_pause=True)
        - PENDING_BREAKOUT: PAUSE grid (return should_pause=True)
        
        current_data: DataFrame with latest market data and features
        Returns: dict with grid parameters and pause flag
        """
        # =====================================================================
        # LOAD ADAPTIVE PARAMETERS FROM LEARNING ENGINE
        # These replace hardcoded config values with data-driven decisions
        # =====================================================================
        adaptive_params = {}
        if get_adaptive_engine is not None:
            try:
                adaptive_engine = get_adaptive_engine()
                adaptive_params = adaptive_engine.get_adaptive_config()
                self.logger.debug(f"Using adaptive parameters from Learning Engine")
            except Exception as e:
                self.logger.warning(f"Could not load adaptive params: {e}, using config defaults")
        
        # Helper function to get adaptive or config value
        def get_param(name, config_default):
            return adaptive_params.get(name, getattr(config, name, config_default))
        
        # Ensure features are calculated
        if 'atr_ratio' not in current_data.columns:
            current_data = DataProvider.create_ml_features(current_data)
        
        # Get latest features as DataFrame (not Series)
        latest_features = current_data.iloc[[-1]]
        
        # Predict volatility WITH MODEL DRIFT DETECTION
        # Pass current_data for drift detection to compare predicted vs actual ATR
        predicted_atr = self.predict_volatility(latest_features, current_data=current_data)
        
        # Classify regime (now returns 4+ states)
        regime = self.classify_regime(current_data)
        
        # Get trend direction
        trend_direction = self.get_trend_direction(current_data)
        
        # =====================================================================
        # CHECK GRID ENABLED FROM ADAPTIVE ENGINE
        # =====================================================================
        grid_enabled = get_param('GRID_ENABLED', True)
        if not grid_enabled:
            self.logger.warning("Grid trading DISABLED by Adaptive Engine (losing money)")
        
        # Check if should use trend following mode (ADAPTIVE from Learning Engine)
        # Learning Engine can disable TF if it's losing money
        tf_enabled_adaptive = get_param('TREND_FOLLOW_ENABLED', config.TREND_FOLLOW_ENABLED)
        use_trend_following = tf_enabled_adaptive and regime in ['TRENDING', 'STRONG_TREND']
        
        if not tf_enabled_adaptive and regime in ['TRENDING', 'STRONG_TREND']:
            self.logger.warning("Trend Following DISABLED by Adaptive Engine (losing money)")
        
        # =====================================================================
        # CRITICAL: CHECK SESSION TRADING DISABLED BEFORE ANY TRADING MODE
        # This ensures NIGHT session blocks BOTH Grid and Trend Following
        # =====================================================================
        import utils
        current_session = utils.get_current_session()
        session_name = current_session.get('name', 'EUROPE')
        
        if current_session.get('trading_disabled', False) or current_session.get('max_positions', 2) == 0:
            self.logger.warning(
                f"Trading DISABLED for session {session_name}: {current_session.get('description', 'No trading')}"
            )
            return {
                'grid_step_pips': 0,
                'tp_pips': 0,
                'regime': regime,
                'predicted_atr': predicted_atr,
                'volatility_ratio': predicted_atr / self.baseline_atr,
                'should_pause': True,
                'use_trend_following': False,  # CRITICAL: Disable TF for disabled sessions
                'trend_direction': trend_direction,
                'max_positions': 0,
                'session_trading_disabled': True,
                'session_name': session_name,
                'volatility_components': self._last_vol_components,
            }
        
        # Only pause for PENDING_BREAKOUT if adaptive engine says so
        pending_breakout_enabled = get_param('PENDING_BREAKOUT_TRADE_ENABLED', True)
        should_pause = regime == 'PENDING_BREAKOUT' and not pending_breakout_enabled
        
        if should_pause:
            self.logger.warning(
                f"Grid PAUSED due to {regime}. "
                f"Adaptive Engine disabled PENDING_BREAKOUT trading (losing money)."
            )
            return {
                'grid_step_pips': 0,
                'tp_pips': 0,
                'regime': regime,
                'predicted_atr': predicted_atr,
                'volatility_ratio': predicted_atr / self.baseline_atr,
                'should_pause': True,
                'use_trend_following': False,
                'trend_direction': trend_direction,
                'max_positions': 0,
                'volatility_components': self._last_vol_components,
            }
        
        # TREND FOLLOWING MODE for TRENDING and STRONG_TREND
        if use_trend_following:
            # ATR-based TF SL (fully adaptive — clamps scale with ATR)
            if getattr(config, 'TF_SL_ATR_ENABLED', False) and predicted_atr > 0:
                atr_pips = predicted_atr * 100  # Convert to pips
                # SL = ATR × multiplier
                raw_sl = atr_pips * getattr(config, 'TF_SL_ATR_MULTIPLIER', 1.0)
                # ATR-relative clamps (scale automatically with gold price)
                atr_sl_min = atr_pips * getattr(config, 'TF_SL_MIN_ATR_MULT', 0.3)
                atr_sl_max = atr_pips * getattr(config, 'TF_SL_MAX_ATR_MULT', 2.0)
                sl_pips = max(atr_sl_min, min(atr_sl_max, raw_sl))
                # Absolute safety nets (only for edge cases)
                abs_min = getattr(config, 'TF_SL_MIN_PIPS', 40)
                abs_max = getattr(config, 'TF_SL_MAX_PIPS', 5000)
                sl_pips = max(abs_min, min(abs_max, sl_pips))
                self.logger.info(
                    f"TF SL ATR-based: ATR={predicted_atr:.2f} ({atr_pips:.0f}p) × {config.TF_SL_ATR_MULTIPLIER} "
                    f"= {raw_sl:.0f}p, ATR-clamp [{atr_sl_min:.0f},{atr_sl_max:.0f}] -> {sl_pips:.0f}p"
                )
            else:
                sl_pips = config.TREND_FOLLOW_SL_PIPS
            tp_pips = config.TREND_FOLLOW_TP_PIPS
            max_positions = get_param('MAX_TREND_FOLLOW_POSITIONS', config.TREND_FOLLOW_MAX_POSITIONS)
            
            # Get session-based lot multiplier from adaptive engine
            session_key = f'SESSION_{session_name.replace("-", "_").replace(" ", "_")}_LOT_MULTIPLIER'
            session_lot_mult = get_param(session_key, 1.0)
            
            # Reduce lot size in STRONG_TREND (more risky)
            lot_size_multiplier = session_lot_mult  # Start with session multiplier
            if regime == 'STRONG_TREND' and config.STRONG_TREND_TRADE_ENABLED:
                lot_size_multiplier *= config.STRONG_TREND_REDUCED_SIZE  # 50%
            elif regime == 'STRONG_TREND' and not config.STRONG_TREND_TRADE_ENABLED:
                # If strong trend trading disabled, pause
                self.logger.warning(
                    f"STRONG_TREND detected but trading disabled. PAUSING."
                )
                return {
                    'grid_step_pips': 0,
                    'tp_pips': 0,
                    'regime': regime,
                    'predicted_atr': predicted_atr,
                    'volatility_ratio': predicted_atr / self.baseline_atr,
                    'should_pause': True,
                    'use_trend_following': False,
                    'trend_direction': trend_direction,
                    'max_positions': 0,
                    'volatility_components': self._last_vol_components,
                }
            
            self.logger.info(
                f"TREND FOLLOWING MODE: Regime={regime}, Direction={trend_direction}, "
                f"SL={sl_pips} pips, TP={tp_pips} pips, MaxPos={max_positions}, "
                f"LotMultiplier={lot_size_multiplier:.1f}"
            )
            
            # =====================================================================
            # ML-ADAPTIVE ADX THRESHOLD (from Learning Engine + volatility adjustment)
            # =====================================================================
            # Get base threshold from adaptive engine (learned from trade history)
            base_adx_threshold = get_param('TF_ADX_MIN_THRESHOLD', config.TF_ADX_MIN_THRESHOLD)
            volatility_ratio = predicted_atr / self.baseline_atr
            
            # Further adjust based on current volatility:
            # - High volatility (ratio > 1.2): Lower threshold (strong trends are reliable)
            # - Low volatility (ratio < 0.8): Higher threshold (need stronger confirmation)
            # - Normal volatility: Use base threshold
            if volatility_ratio > 1.2:
                # High volatility: lower threshold, trends are more reliable
                adx_adjustment = -5  # 25 -> 20
            elif volatility_ratio > 1.0:
                # Slightly elevated: small reduction
                adx_adjustment = -2  # 25 -> 23
            elif volatility_ratio < 0.8:
                # Low volatility: need stronger ADX confirmation
                adx_adjustment = 5   # 25 -> 30
            elif volatility_ratio < 0.9:
                # Slightly low: small increase
                adx_adjustment = 2   # 25 -> 27
            else:
                # Normal volatility
                adx_adjustment = 0
            
            # Regime-based adjustment
            if regime == 'STRONG_TREND':
                # Strong trends need less confirmation (already confirmed)
                adx_adjustment -= 3  # Further reduce threshold
            
            # Calculate final adaptive threshold (clamp between 15 and 35)
            adaptive_adx_threshold = max(15, min(35, base_adx_threshold + adx_adjustment))
            
            self.logger.debug(
                f"ADX Threshold: base={base_adx_threshold}, vol_ratio={volatility_ratio:.2f}, "
                f"adjustment={adx_adjustment:+d}, final={adaptive_adx_threshold}"
            )
            
            return {
                'grid_step_pips': 0,  # Not used in trend following
                'tp_pips': tp_pips,
                'sl_pips': sl_pips,
                'regime': regime,
                'predicted_atr': predicted_atr,
                'volatility_ratio': volatility_ratio,
                'should_pause': False,
                'use_trend_following': True,
                'trend_direction': trend_direction,
                'max_positions': max_positions,
                'counter_trend_allowed': False,  # Never counter-trend in trend following
                'lot_size_multiplier': lot_size_multiplier,
                
                # ML-Adaptive ADX threshold
                'tf_adx_min_threshold': adaptive_adx_threshold,
                
                # Trend following specific settings
                'trend_trailing_activation': config.TREND_FOLLOW_TRAILING_ACTIVATION,
                'trend_trailing_distance': config.TREND_FOLLOW_TRAILING_DISTANCE,
                'trend_pullback_rsi_buy': config.TREND_FOLLOW_PULLBACK_RSI_BUY,
                'trend_pullback_rsi_sell': config.TREND_FOLLOW_PULLBACK_RSI_SELL,
                
                # Disable grid filters in trend mode
                'rsi_filter_enabled': False,
                'zscore_filter_enabled': False,
                'mtf_filter_enabled': True,
                'mtf_strict_mode': True,
                
                'volatility_components': self._last_vol_components,
            }
        
        # ========================================
        # ADAPTIVE THRESHOLD SYSTEM
        # Adjusts filter thresholds based on:
        # 1. Regime (SIDEWAYS/MILD_TREND)
        # 2. Trading session (ASIA/EUROPE/OVERLAP/US/NIGHT)
        # 3. Volatility prediction (ATR ratio)
        # ========================================
        
        # Note: current_session and session_name already set above in the 
        # trading_disabled check. Reuse them here for filter settings.
        
        # USE SESSION-SPECIFIC FILTER SETTINGS (from config.py SESSION_*)
        # These can override regime-based defaults
        session_rsi_filter = current_session.get('rsi_filter_enabled', None)
        session_zscore_filter = current_session.get('zscore_filter_enabled', None)
        session_rsi_oversold = current_session.get('rsi_oversold', None)
        session_rsi_overbought = current_session.get('rsi_overbought', None)
        session_zscore_threshold = current_session.get('zscore_threshold', None)
        
        # Base thresholds from config (can be overridden by session)
        base_zscore_threshold = session_zscore_threshold if session_zscore_threshold is not None else config.ZSCORE_ENTRY_MIN  # 0.5
        base_rsi_oversold = session_rsi_oversold if session_rsi_oversold is not None else config.RSI_OVERSOLD          # 50
        base_rsi_overbought = session_rsi_overbought if session_rsi_overbought is not None else config.RSI_OVERBOUGHT      # 50
        
        # SESSION-BASED MULTIPLIERS
        # Higher multiplier = wider threshold = fewer but safer trades
        session_multipliers = {
            'ASIA': 0.7,           # Low volatility -> tighter thresholds, more trades
            'EUROPE': 1.3,         # Medium-high volatility -> wider thresholds (was 1.0)
            'EU-US OVERLAP': 1.5,  # High volatility -> wider thresholds, safer trades
            'US': 1.2,             # Medium-high volatility
            'NIGHT': 1.5           # Better to be conservative (was 0.8)
        }
        session_multiplier = session_multipliers.get(session_name, 1.0)
        
        # VOLATILITY-BASED ADJUSTMENT
        # Scale thresholds based on predicted volatility
        volatility_ratio = predicted_atr / self.baseline_atr if self.baseline_atr > 0 else 1.0
        
        # Volatility multiplier: high vol -> wider thresholds
        if volatility_ratio > 1.3:
            vol_multiplier = 1.4  # Very high volatility
        elif volatility_ratio > 1.1:
            vol_multiplier = 1.2  # High volatility
        elif volatility_ratio < 0.7:
            vol_multiplier = 0.7  # Very low volatility
        elif volatility_ratio < 0.9:
            vol_multiplier = 0.85  # Low volatility
        else:
            vol_multiplier = 1.0  # Normal volatility
        
        if regime == 'SIDEWAYS':
            # Grid spacing scaled to ATR for M5 (0.6× ATR gives reasonable grid density)
            grid_multiplier = 0.6
            tp_multiplier = config.TP_MULTIPLIER_LOW_VOL  # 1.3 (wider TP)
            max_positions = current_session.get('max_positions', 2)  # Use session limit
            counter_trend_allowed = True
            
            # USE SESSION CONFIG for filter settings (if defined), otherwise use defaults
            rsi_filter_enabled = session_rsi_filter if session_rsi_filter is not None else True
            zscore_filter_enabled = session_zscore_filter if session_zscore_filter is not None else True
            mtf_filter_enabled = False
            mtf_strict_mode = False
            
            # REGIME-BASED THRESHOLD ADJUSTMENT
            # SIDEWAYS = strong mean reversion -> can use tighter thresholds
            regime_multiplier = 0.8  # Tighter thresholds, more trades
            
            # RSI adjustments for SIDEWAYS (stricter to catch extremes)
            rsi_oversold_adj = max(30, base_rsi_oversold - 10)   # 40 instead of 50
            rsi_overbought_adj = min(70, base_rsi_overbought + 10)  # 60 instead of 50
            
        elif regime == 'MILD_TREND':
            # IMPROVED: Balance between safety and profit capture
            # Grid narrower than before to capture more entries, but still wider than SIDEWAYS
            grid_multiplier = 1.3  # Reduced from 1.5 for more entries (was too conservative)
            tp_multiplier = 1.5    # Increased from 1.2 for better profit capture
            
            # Allow 2 positions in MILD_TREND (was only 1 - too conservative)
            # This allows both trend-aligned and mean-reversion entries
            max_positions = min(2, current_session.get('max_positions', 2))
            
            # SMART COUNTER-TREND: Only allow if RSI is extreme (strong mean reversion signal)
            counter_trend_allowed = True  # But will be filtered by strict RSI below
            
            # USE SESSION CONFIG for filter settings (if defined), otherwise use defaults
            rsi_filter_enabled = session_rsi_filter if session_rsi_filter is not None else True
            zscore_filter_enabled = session_zscore_filter if session_zscore_filter is not None else True
            mtf_filter_enabled = True   # ENABLED for MTF confluence (M15)
            mtf_strict_mode = False     # Warning mode, not blocking
            
            # REGIME-BASED THRESHOLD ADJUSTMENT
            # MILD_TREND = moderate momentum -> slightly relaxed thresholds for more entries
            regime_multiplier = 1.1  # Reduced from 1.3 to allow more entries
            
            # RSI adjustments for MILD_TREND
            # WITH-TREND entries: More relaxed (RSI 45/55) - capture trend momentum
            # COUNTER-TREND entries: Stricter (RSI 35/65) - only when oversold/overbought
            rsi_oversold_adj = max(35, base_rsi_oversold - 5)    # 35-45 range
            rsi_overbought_adj = min(65, base_rsi_overbought + 5)  # 55-65 range
            
            # TREND DIRECTION BIAS: Strong preference for trend-aligned trades
            # Counter-trend trades filtered to 30% (skip 70%) instead of 50%
            trend_direction_bias = True
            
            # HYBRID MODE: Enable partial TF behavior for MILD_TREND
            # This allows using TF trailing stops for trend-aligned grid entries
            use_hybrid_tf = True
            
        else:
            # Fallback (shouldn't happen)
            grid_multiplier = 1.0
            tp_multiplier = 1.0
            max_positions = 2
            counter_trend_allowed = True
            regime_multiplier = 1.0
            rsi_oversold_adj = base_rsi_oversold
            rsi_overbought_adj = base_rsi_overbought
            
            # Default filters
            rsi_filter_enabled = config.RSI_FILTER_ENABLED
            zscore_filter_enabled = config.ZSCORE_FILTER_ENABLED
            mtf_filter_enabled = config.MTF_FILTER_ENABLED
            mtf_strict_mode = config.MTF_STRICT_MODE
        
        # =====================================================================
        # CALCULATE FINAL ADAPTIVE THRESHOLDS
        # PRIORITY: Learning Engine (performance-based) > ML calculation > config
        # =====================================================================
        combined_multiplier = session_multiplier * vol_multiplier * regime_multiplier
        
        # Check if Learning Engine has adaptive thresholds (performance-based)
        le_rsi_oversold = adaptive_params.get('ADAPTIVE_RSI_OVERSOLD')
        le_rsi_overbought = adaptive_params.get('ADAPTIVE_RSI_OVERBOUGHT')
        le_zscore = adaptive_params.get('ADAPTIVE_ZSCORE_THRESHOLD')
        
        if le_rsi_oversold is not None and le_rsi_overbought is not None and le_zscore is not None:
            # USE LEARNING ENGINE values (performance-based from trade history)
            adaptive_rsi_oversold = le_rsi_oversold
            adaptive_rsi_overbought = le_rsi_overbought
            adaptive_zscore_threshold = le_zscore
            self.logger.debug(
                f"Using Learning Engine thresholds: RSI=[{le_rsi_oversold},{le_rsi_overbought}], Z={le_zscore}"
            )
        else:
            # FALLBACK: Calculate from session/volatility/regime multipliers
            # Z-Score adaptive threshold
            adaptive_zscore_threshold = base_zscore_threshold * combined_multiplier
            adaptive_zscore_threshold = max(0.3, min(2.0, adaptive_zscore_threshold))
            
            # RSI adaptive thresholds
            rsi_adjustment = int((combined_multiplier - 1.0) * 10)
            adaptive_rsi_oversold = max(20, min(50, rsi_oversold_adj - rsi_adjustment))
            adaptive_rsi_overbought = max(50, min(80, rsi_overbought_adj + rsi_adjustment))
        
        # Calculate grid step from ATR (more dynamic than fixed multiplier)
        grid_step_pips = predicted_atr * 100 * grid_multiplier  # ATR in price -> pips
        
        # Apply bounds
        grid_step_pips = max(config.MIN_GRID_STEP_PIPS, grid_step_pips)
        grid_step_pips = min(config.MAX_GRID_STEP_PIPS, grid_step_pips)
       
        # Calculate Take Profit
        tp_pips = config.BASE_TP_PIPS * tp_multiplier
        
        self.logger.info(
            f"GRID MODE: GridStep={grid_step_pips:.1f} pips, "
            f"TP={tp_pips:.1f} pips, Regime={regime}, "
            f"Trend={trend_direction}, "
            f"Predicted ATR={predicted_atr:.2f}, "
            f"Max Positions={max_positions}, "
            f"Filters: RSI={rsi_filter_enabled}, Z={zscore_filter_enabled}, MTF={mtf_filter_enabled}(strict={mtf_strict_mode})"
        )
        
        self.logger.info(
            f"ADAPTIVE THRESHOLDS: Session={session_name}(x{session_multiplier}), "
            f"Vol={volatility_ratio:.2f}(x{vol_multiplier}), "
            f"Regime(x{regime_multiplier}) -> "
            f"Z-Threshold={adaptive_zscore_threshold:.2f}, "
            f"RSI=[{adaptive_rsi_oversold},{adaptive_rsi_overbought}]"
        )
        
        # MILD_TREND specific: trend direction bias (reduce counter-trend trades by 50%)
        # This is set in the MILD_TREND block above
        trend_direction_bias_enabled = regime == 'MILD_TREND'
        
        return {
            'grid_step_pips': grid_step_pips,
            'tp_pips': tp_pips,
            'regime': regime,
            'predicted_atr': predicted_atr,
            'volatility_ratio': predicted_atr / self.baseline_atr,
            'should_pause': False,
            'use_trend_following': False,
            'trend_direction': trend_direction,
            'max_positions': max_positions,
            'counter_trend_allowed': counter_trend_allowed,
            
            # ADAPTIVE FILTER SETTINGS
            'rsi_filter_enabled': rsi_filter_enabled,
            'zscore_filter_enabled': zscore_filter_enabled,
            'mtf_filter_enabled': mtf_filter_enabled,
            'mtf_strict_mode': mtf_strict_mode,
            
            # MILD_TREND: Trend direction bias (prefer trades with trend)
            'trend_direction_bias': trend_direction_bias_enabled,
            
            # MILD_TREND: Hybrid TF mode (use TF trailing stops for trend-aligned entries)
            'use_hybrid_tf': regime == 'MILD_TREND',
            
            # ADAPTIVE THRESHOLDS (NEW)
            'adaptive_zscore_threshold': adaptive_zscore_threshold,
            'adaptive_rsi_oversold': adaptive_rsi_oversold,
            'adaptive_rsi_overbought': adaptive_rsi_overbought,
            'session_name': session_name,
            'session_multiplier': session_multiplier,
            'vol_multiplier': vol_multiplier,
            'regime_multiplier': regime_multiplier,
            
            # Real volatility component values for online learning feedback (Extension 4)
            'volatility_components': self._last_vol_components,
        }
    
    # ========================================
    # MODEL PERSISTENCE
    # ========================================
    
    def save_model(self):
        """Save trained model and scaler to disk"""
        if not self.is_trained:
            self.logger.warning("No trained model to save")
            return
        
        # Ensure directory exists
        utils.ensure_directory_exists(config.MODEL_SAVE_PATH)
        utils.ensure_directory_exists(config.SCALER_SAVE_PATH)
        
        # Save model
        with open(config.MODEL_SAVE_PATH, 'wb') as f:
            pickle.dump({
                'model': self.model,
                'baseline_atr': self.baseline_atr,
                'feature_columns': self.feature_columns,
                'model_type': config.ML_MODEL_TYPE
            }, f)
        
        # Save scaler
        with open(config.SCALER_SAVE_PATH, 'wb') as f:
            pickle.dump(self.scaler, f)
        
        self.logger.info(f"Model saved to {config.MODEL_SAVE_PATH}")
    
    def load_model(self):
        """Load trained model and scaler from disk"""
        if not os.path.exists(config.MODEL_SAVE_PATH):
            self.logger.info("No saved model found")
            return False
        
        try:
            # Load model
            with open(config.MODEL_SAVE_PATH, 'rb') as f:
                saved_data = pickle.load(f)
                self.model = saved_data['model']
                self.baseline_atr = saved_data['baseline_atr']
                self.feature_columns = saved_data['feature_columns']
            
            # Load scaler
            with open(config.SCALER_SAVE_PATH, 'rb') as f:
                self.scaler = pickle.load(f)
            
            self.is_trained = True
            self.logger.info(f"Model loaded from {config.MODEL_SAVE_PATH}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to load model: {e}")
            return False


# ========================================
# MAIN - Test ML predictor
# ========================================
if __name__ == "__main__":
    print("Testing ML Regime Predictor...")
    
    # Create sample training data
    print("\n1. Generating sample training data...")
    dates = pd.date_range(start='2024-01-01', periods=15000, freq='1min')
    np.random.seed(42)
    
    # Simulate realistic XAUUSD data with trend and volatility
    trend = np.linspace(2000, 2100, 15000)
    noise = np.random.randn(15000).cumsum() * 2
    
    sample_data = pd.DataFrame({
        'timestamp': dates,
        'open': trend + noise,
        'high': trend + noise + abs(np.random.randn(15000) * 3),
        'low': trend + noise - abs(np.random.randn(15000) * 3),
        'close': trend + noise + np.random.randn(15000) * 1,
        'volume': np.random.randint(100, 1000, 15000)
    })
    
    print(f"Sample data: {len(sample_data)} rows")
    
    # Initialize predictor
    print("\n2. Initializing ML Predictor...")
    predictor = MLRegimePredictor()
    
    # Train model
    print("\n3. Training model...")
    metrics = predictor.train_model(sample_data)
    print(f"Training complete. Test R²: {metrics['test_r2']:.4f}")
    
    # Test prediction
    print("\n4. Testing prediction...")
    test_data = DataProvider.calculate_all_indicators(sample_data.tail(1000).copy())
    test_data = DataProvider.create_ml_features(test_data)
    
    # Get dynamic parameters
    params = predictor.get_dynamic_grid_params(test_data)
    print(f"\nDynamic Grid Parameters:")
    print(f"  Grid Step: {params['grid_step_pips']:.1f} pips")
    print(f"  Take Profit: {params['tp_pips']:.1f} pips")
    print(f"  Regime: {params['regime']}")
    print(f"  Predicted ATR: {params['predicted_atr']:.2f}")
    
    print("\n✓ ML Regime Predictor tested successfully")
