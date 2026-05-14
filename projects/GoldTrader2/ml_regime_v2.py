"""
Adaptive M1 Gold Grid Bot - ML Regime Prediction V2
Uses LightGBM instead of RandomForest for faster training on CPU-only servers

V2 inherits all methods from V1 (MLRegimePredictor) but uses LightGBM for training.
"""

import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
import pickle
import os
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_squared_error, r2_score
import config
import utils
from data_provider import DataProvider

logger = utils.setup_logging()

# Import base class
from ml_regime import MLRegimePredictor


class MLRegimePredictorV2(MLRegimePredictor):
    """
    ML-based regime predictor V2 - Uses LightGBM instead of RandomForest
    
    Inherits ALL methods from V1 (MLRegimePredictor) including:
    - get_dynamic_grid_params()
    - classify_regime()
    - get_trend_direction()
    - predict_volatility()
    - etc.
    
    Only train_model() is overridden to use LightGBM.
    """
    
    def __init__(self, online_learning_engine=None):
        """Initialize ML Regime Predictor V2"""
        # Don't call super().__init__() as it would try to load V1 model
        self.logger = logger
        self.model = None
        self.scaler = StandardScaler()
        self.baseline_atr = config.BASELINE_ATR
        self.is_trained = False
        self.model_quality = 'UNKNOWN'
        
        # Online Learning Engine (same as V1)
        self.online_engine = online_learning_engine
        
        # Regime hysteresis state - same as V1
        self.last_regime = 'SIDEWAYS'  # Track last regime to prevent oscillation
        
        # Regime debounce: prevent rapid regime switching (must match V1)
        self._regime_change_time = None
        self._regime_hold_minutes = getattr(config, 'REGIME_DEBOUNCE_MINUTES', 2)
        self._regime_change_count = 0
        self._regime_change_hour = None
        
        # For drift detection
        self.prediction_history = []
        self.drift_detected = False
        self.drift_count = 0
        self.drift_blend_ratio = 0.0  # For blending actual/predicted
        self._last_drift_ratio = 1.0
        
        # SIMPLE features - same as V1
        self.feature_columns = [
            'atr_ratio',       # ATR relative to baseline
            'rsi_momentum',    # RSI centered at 0
            'price_vs_ema',    # Price vs EMA deviation
            'range_ratio',     # Range volatility
            'volume_ratio',    # Volume relative
        ]
        
        # V2 model path (separate from V1)
        self.model_path = "models/ml_regime_model_v2.pkl"
        
        # Volatility Ensemble (pass online engine)
        from ml_regime import VolatilityEnsemble
        self.volatility_ensemble = VolatilityEnsemble(online_learning_engine=online_learning_engine)
        
        # Load existing model
        self.load_model()
    
    def train_model(self, historical_data):
        """
        Train model with LightGBM (override V1's RandomForest)
        
        Returns: training metrics dict
        """
        self.logger.info("="*60)
        self.logger.info("TRAINING ML MODEL V2 (LightGBM)")
        self.logger.info("="*60)
        
        # Calculate all indicators
        df = DataProvider.calculate_all_indicators(historical_data.copy())
        df = DataProvider.create_ml_features(df)
        
        # Create target (CURRENT ATR - same as V1)
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        df['atr_future'] = df[atr_col]
        
        # Drop NaN
        df = df.dropna()
        
        if len(df) < config.MIN_TRAINING_SAMPLES:
            raise ValueError(f"Insufficient data: {len(df)} rows")
        
        self.logger.info(f"Training data: {len(df)} samples")
        
        # Get available features
        available_features = [f for f in self.feature_columns if f in df.columns]
        self.logger.info(f"Features: {len(available_features)} - {available_features}")
        
        # Prepare X, y
        X = df[available_features].values
        y = df['atr_future'].values
        
        # RANDOM SPLIT with SHUFFLE - proven to work
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, shuffle=True
        )
        
        self.logger.info(f"Train: {len(X_train)}, Test: {len(X_test)}")
        
        # Scale features
        X_train_scaled = self.scaler.fit_transform(X_train)
        X_test_scaled = self.scaler.transform(X_test)
        
        # Try LightGBM first, fallback to RandomForest
        try:
            import lightgbm as lgb
            
            self.logger.info("Training LightGBM model with HEAVY regularization...")
            
            self.model = lgb.LGBMRegressor(
                n_estimators=30,         # VERY FEW trees
                max_depth=3,             # VERY SHALLOW
                learning_rate=0.03,      # VERY LOW learning rate
                num_leaves=7,            # VERY FEW leaves (2^3 - 1)
                min_child_samples=100,   # Need 100 samples per leaf
                subsample=0.5,           # Only 50% of data per tree
                colsample_bytree=0.5,    # Only 50% of features
                reg_alpha=1.0,           # STRONG L1 regularization
                reg_lambda=1.0,          # STRONG L2 regularization
                random_state=42,
                n_jobs=-1,
                verbose=-1
            )
            
            # Use early stopping with validation set
            eval_set = [(X_test_scaled, y_test)]
            self.model.fit(
                X_train_scaled, y_train,
                eval_set=eval_set,
                callbacks=[lgb.early_stopping(stopping_rounds=10, verbose=False)]
            )
            
            model_type = "LightGBM"
            
        except ImportError:
            self.logger.warning("LightGBM not installed, using RandomForest")
            
            from sklearn.ensemble import RandomForestRegressor
            self.model = RandomForestRegressor(
                n_estimators=30,
                max_depth=4,
                min_samples_split=50,
                min_samples_leaf=20,
                max_features=0.7,
                random_state=42,
                n_jobs=-1
            )
            self.model.fit(X_train_scaled, y_train)
            model_type = "RandomForest"
        
        # Evaluate
        y_pred_train = self.model.predict(X_train_scaled)
        y_pred_test = self.model.predict(X_test_scaled)
        
        train_r2 = r2_score(y_train, y_pred_train)
        test_r2 = r2_score(y_test, y_pred_test)
        train_mse = mean_squared_error(y_train, y_pred_train)
        test_mse = mean_squared_error(y_test, y_pred_test)
        
        gap = abs(train_r2 - test_r2)
        
        # Determine model quality
        if test_r2 >= 0.15 and gap < 0.15:
            self.model_quality = 'GOOD'
        elif test_r2 >= 0 and gap < 0.3:
            self.model_quality = 'WEAK'
        elif test_r2 < -0.5 or gap > 0.5:
            self.model_quality = 'UNUSABLE'
        else:
            self.model_quality = 'POOR'
        
        self.logger.info(f"Model: {model_type}")
        self.logger.info(f"Train R^2: {train_r2:.4f}, MSE: {train_mse:.4f}")
        self.logger.info(f"Test R^2:  {test_r2:.4f}, MSE: {test_mse:.4f}")
        self.logger.info(f"Gap:      {gap:.4f}")
        self.logger.info(f"Model Quality: {self.model_quality}")
        
        # Feature importance
        if hasattr(self.model, 'feature_importances_'):
            self.logger.info("\nFeature Importance:")
            for feat, imp in sorted(
                zip(available_features, self.model.feature_importances_),
                key=lambda x: -x[1]
            )[:5]:
                self.logger.info(f"  {feat}: {imp:.3f}")
        
        # Save model
        self.is_trained = True
        self.save_model()
        
        # Calculate baseline ATR
        if atr_col in df.columns:
            self.baseline_atr = df[atr_col].median()
            self.logger.info(f"Baseline ATR: {self.baseline_atr:.2f}")
        
        return {
            'train_r2': train_r2,
            'test_r2': test_r2,
            'train_mse': train_mse,
            'test_mse': test_mse,
            'gap': gap,
            'model_quality': self.model_quality,
            'model_type': model_type
        }
    
    def save_model(self):
        """Save model to disk (V2 path)"""
        try:
            model_data = {
                'model': self.model,
                'scaler': self.scaler,
                'feature_columns': self.feature_columns,
                'baseline_atr': self.baseline_atr,
                'model_quality': self.model_quality,
                'is_trained': self.is_trained
            }
            
            os.makedirs(os.path.dirname(self.model_path), exist_ok=True)
            with open(self.model_path, 'wb') as f:
                pickle.dump(model_data, f)
            
            self.logger.info(f"Model V2 saved to {self.model_path}")
            
        except Exception as e:
            self.logger.error(f"Failed to save model: {e}")
    
    def load_model(self):
        """Load model from disk (V2 path)"""
        try:
            if os.path.exists(self.model_path):
                with open(self.model_path, 'rb') as f:
                    model_data = pickle.load(f)
                
                self.model = model_data.get('model')
                self.scaler = model_data.get('scaler', StandardScaler())
                self.feature_columns = model_data.get('feature_columns', self.feature_columns)
                self.baseline_atr = model_data.get('baseline_atr', config.BASELINE_ATR)
                self.model_quality = model_data.get('model_quality', 'UNKNOWN')
                self.is_trained = model_data.get('is_trained', False)
                
                self.logger.info(f"Model V2 loaded: quality={self.model_quality}")
                return True
        except Exception as e:
            self.logger.warning(f"Could not load model V2: {e}")
        
        return False


# ============================================================================
# TEST SCRIPT
# ============================================================================
if __name__ == "__main__":
    import MetaTrader5 as mt5
    
    print("="*60)
    print("TEST ML REGIME PREDICTOR V2 (LightGBM)")
    print("="*60)
    
    # Connect to MT5
    if not mt5.initialize():
        print("Cannot connect to MT5")
        exit()
    
    print("✓ Connected to MT5")
    
    # Get data
    dp = DataProvider(mode='LIVE')
    data = dp.get_m1_data(count=10000)
    print(f"✓ Loaded {len(data)} M1 candles")
    
    # Train model
    predictor = MLRegimePredictorV2()
    metrics = predictor.train_model(data)
    
    print("\n" + "="*60)
    print("RESULTS:")
    print("="*60)
    print(f"Model Type:     {metrics['model_type']}")
    print(f"Train R²:       {metrics['train_r2']:.4f}")
    print(f"Test R²:        {metrics['test_r2']:.4f}")
    print(f"Gap:            {metrics['gap']:.4f}")
    print(f"Model Quality:  {metrics['model_quality']}")
    
    # Test get_dynamic_grid_params (inherited from V1)
    print("\n" + "-"*60)
    print("TEST INHERITED METHODS:")
    recent_data = dp.get_m1_data(count=500)
    recent_data = dp.calculate_all_indicators(recent_data)
    
    try:
        params = predictor.get_dynamic_grid_params(recent_data)
        print(f"✓ get_dynamic_grid_params() works!")
        print(f"  - grid_step_pips: {params.get('grid_step_pips')}")
        print(f"  - predicted_atr: {params.get('predicted_atr'):.2f}")
        print(f"  - regime: {params.get('regime')}")
    except Exception as e:
        print(f"✗ get_dynamic_grid_params() FAILED: {e}")
    
    mt5.shutdown()
    print("\n✓ Done!")
