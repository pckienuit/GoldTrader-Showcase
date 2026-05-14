"""
Adaptive M1 Gold Grid Bot - Continuous Learning Engine
Implements auto-retrain, performance tracking, and adaptive optimization
"""

import pandas as pd
import numpy as np
import json
import os
from datetime import datetime, timedelta
import config
import utils
from data_provider import DataProvider

# NOTE: MLRegimePredictor imported lazily to avoid circular import with ml_regime.py
# Use TYPE_CHECKING for type hints only
from typing import TYPE_CHECKING, Optional
if TYPE_CHECKING:
    from ml_regime import MLRegimePredictor

# Import for Pure Live Training
try:
    from trade_history_logger import get_trade_logger
except ImportError:
    get_trade_logger = None

logger = utils.setup_logging()

class LearningEngine:
    """
    Continuous Learning Engine
    
    Features:
    1. Auto-retrain ML model với dữ liệu mới
    2. Track prediction accuracy vs actual results
    3. Learn from trade outcomes
    4. Model versioning and rollback
    5. Performance metrics tracking
    """
    
    def __init__(self):
        """Initialize Learning Engine"""
        self.logger = logger
        self.performance_log_path = "logs/performance_tracking.jsonl"
        self.model_version_dir = "models/versions"
        self.trade_feedback_path = "logs/trade_feedback.jsonl"
        
        # Ensure directories exist
        utils.ensure_directory_exists(self.performance_log_path)
        utils.ensure_directory_exists(os.path.join(self.model_version_dir, "dummy.pkl"))
        utils.ensure_directory_exists(self.trade_feedback_path)
        
        # Load last training timestamp
        self.last_training_time = self._load_last_training_time()
        
        self.logger.info("Learning Engine initialized")
    
    # ========================================
    # AUTO-RETRAIN
    # ========================================
    
    def should_retrain(self, ml_predictor=None):
        """
        Check if model should be retrained
        
        Conditions:
        1. Time-based: Every RETRAIN_FREQUENCY_DAYS days
        2. Performance-based: If prediction error exceeds threshold
        3. Drift-based: If model drift is detected persistently
        
        ml_predictor: Optional MLRegimePredictor to check drift status
        Returns: True if retrain needed
        """
        # Time-based check
        if self.last_training_time is None:
            self.logger.info("No training history found, retrain recommended")
            return True
        
        days_since_training = (datetime.now() - self.last_training_time).days
        
        if days_since_training >= config.RETRAIN_FREQUENCY_DAYS:
            self.logger.info(f"Retrain due: {days_since_training} days since last training")
            return True
        
        # Performance-based check (M1: lower threshold for faster response)
        recent_accuracy = self._get_recent_prediction_accuracy()
        if recent_accuracy is not None and recent_accuracy < 0.55:
            self.logger.warning(f"Low prediction accuracy: {recent_accuracy:.2%}, retrain recommended")
            return True
        
        # =====================================================================
        # DRIFT-BASED RETRAIN CHECK
        # If model drift is detected persistently, trigger immediate retrain
        # =====================================================================
        if ml_predictor is not None:
            try:
                drift_stats = ml_predictor.get_drift_statistics()
                
                # Check if drift is detected and persistent
                if drift_stats.get('drift_detected', False):
                    drift_count = drift_stats.get('drift_count', 0)
                    avg_drift_ratio = drift_stats.get('avg_drift_ratio', 1.0)
                    
                    # Trigger retrain if:
                    # 1. Drift count >= 5 (persistent drift)
                    # 2. OR average drift ratio >= 2.5 (severe drift)
                    if drift_count >= 5:
                        self.logger.warning(
                            f"MODEL DRIFT RETRAIN: Persistent drift detected "
                            f"(count={drift_count}, avg_ratio={avg_drift_ratio:.2f}). "
                            f"Triggering immediate retrain!"
                        )
                        return True
                    
                    if avg_drift_ratio >= 2.5:
                        self.logger.warning(
                            f"MODEL DRIFT RETRAIN: Severe average drift "
                            f"(ratio={avg_drift_ratio:.2f}). Triggering immediate retrain!"
                        )
                        return True
                        
            except Exception as e:
                self.logger.debug(f"Could not check drift status: {e}")
        
        self.logger.debug(f"No retrain needed (last trained {days_since_training} days ago)")
        return False
    
    def auto_retrain_model(self, data_provider, ml_predictor):
        """
        Automatically retrain ML model with latest data
        
        PURE LIVE TRAINING MODE:
        1. Primary: Use live trade history (if enough trades available)
        2. Fallback: Use historical M1 data from MT5 (if live trades insufficient)
        
        Process:
        1. Backup current model (versioning)
        2. Load live trade history OR fetch historical data
        3. Retrain model
        4. Evaluate performance
        5. Rollback if new model performs worse
        
        data_provider: DataProvider instance
        ml_predictor: MLRegimePredictor instance
        Returns: True if retrain successful
        """
        self.logger.info("="*60)
        self.logger.info("AUTO-RETRAINING ML MODEL")
        self.logger.info("="*60)
        
        try:
            # Step 1: Backup current model
            self._backup_current_model()
            
            # Step 2: Determine data source - PURE LIVE TRAINING
            training_data = None
            training_source = "none"
            
            if config.LIVE_TRAINING_ENABLED:
                # Try to load live trade history first
                live_trades = self._load_live_trade_history()
                
                if len(live_trades) >= config.LIVE_TRAINING_MIN_TRADES:
                    self.logger.info(f"PURE LIVE TRAINING: Using {len(live_trades)} live trades")
                    training_data = self._convert_trades_to_training_data(live_trades, data_provider)
                    training_source = "live_trades"
                else:
                    self.logger.info(
                        f"Live trades insufficient: {len(live_trades)}/{config.LIVE_TRAINING_MIN_TRADES}. "
                    )
                    if config.LIVE_TRAINING_FALLBACK_BACKTEST:
                        self.logger.info("Falling back to historical M1 data...")
                    else:
                        self.logger.warning("Live training fallback disabled, skipping retrain")
                        return False
            
            # Fallback: Use historical data from MT5
            if training_data is None or training_data.empty:
                self.logger.info("Fetching latest historical data from MT5...")
                training_data = data_provider.get_m1_data(count=30000)  # Last ~21 days
                training_source = "historical_mt5"
            
            if training_data is None or training_data.empty or len(training_data) < config.MIN_TRAINING_SAMPLES:
                self.logger.error(f"Insufficient data for training: {len(training_data) if training_data is not None else 0} rows")
                return False
            
            self.logger.info(f"Training source: {training_source}, samples: {len(training_data)}")
            
            # Step 3: Train new model
            self.logger.info(f"Training new model on {len(training_data)} samples...")
            metrics = ml_predictor.train_model(training_data)
            
            # Step 4: Evaluate performance with STRICT overfitting check
            self.logger.info(f"New model metrics: R^2={metrics['test_r2']:.4f}")
            
            # =====================================================================
            # STRICT MODEL QUALITY CHECK
            # R² < 0 means model is WORSE than just predicting the mean
            # This indicates severe overfitting or data mismatch
            # =====================================================================
            is_overfitting = (
                metrics['test_r2'] < 0 or                           # Negative R² = worse than mean
                (metrics['train_r2'] > 0.8 and metrics['test_r2'] < 0.2)  # Large train/test gap
            )
            
            if is_overfitting:
                self.logger.warning(
                    f"OVERFITTING DETECTED: Train R²={metrics['train_r2']:.4f}, Test R²={metrics['test_r2']:.4f}"
                )
                
                # ALWAYS rollback if test R² is negative (model is useless)
                if metrics['test_r2'] < 0:
                    self.logger.error(
                        "Negative Test R² indicates model performs WORSE than baseline. "
                        "Rolling back to previous model..."
                    )
                    if self._rollback_to_previous_model(ml_predictor):
                        self.logger.info("Successfully rolled back to previous model")
                        return False
                    else:
                        self.logger.warning("No previous model to rollback to. Using current model with caution.")
                
                # For moderate overfitting, compare with previous
                prev_metrics = self._load_previous_model_metrics()
                if prev_metrics and prev_metrics.get('test_r2', -999) > metrics['test_r2']:
                    self.logger.warning("Previous model had better test performance. Rolling back...")
                    self._rollback_to_previous_model(ml_predictor)
                    return False
            
            # Step 5: Save training timestamp and source info
            self.last_training_time = datetime.now()
            self._save_last_training_time()
            
            # Step 6: Log retrain event with source info
            metrics['training_source'] = training_source
            metrics['training_samples'] = len(training_data)
            self._log_retrain_event(metrics)
            
            self.logger.info(f"Model retrained successfully (source: {training_source})")
            return True
            
        except Exception as e:
            self.logger.error(f"Auto-retrain failed: {e}", exc_info=True)
            return False
    
    def _load_live_trade_history(self):
        """
        Load live trade history from trade_history_logger
        
        Returns: list of trade dicts
        """
        trades = []
        
        try:
            # Try using the trade logger instance
            if get_trade_logger is not None:
                trade_logger = get_trade_logger()
                trades = trade_logger.get_recent_trades(count=500)  # Get up to 500 recent trades
                self.logger.info(f"Loaded {len(trades)} trades from TradeHistoryLogger")
                return trades
        except Exception as e:
            self.logger.debug(f"Could not load from TradeHistoryLogger: {e}")
        
        # Fallback: Load directly from JSONL file
        try:
            live_history_path = getattr(config, 'LIVE_TRADE_HISTORY_PATH', 'logs/live_trade_history.jsonl')
            
            if os.path.exists(live_history_path):
                with open(live_history_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        try:
                            trade = json.loads(line.strip())
                            trades.append(trade)
                        except json.JSONDecodeError:
                            continue
                
                self.logger.info(f"Loaded {len(trades)} trades from {live_history_path}")
            else:
                self.logger.info(f"Live trade history file not found: {live_history_path}")
        except Exception as e:
            self.logger.warning(f"Error loading live trade history: {e}")
        
        return trades
    
    def _convert_trades_to_training_data(self, trades, data_provider):
        """
        SIMPLIFIED: Just fetch recent M1 market data for training
        
        Trades are used only for quality metrics, not for creating training data.
        This ensures training data quality is consistent with prediction data.
        
        trades: list of trade dicts (used for logging only)
        data_provider: DataProvider instance for fetching M1 data
        Returns: DataFrame suitable for ML training
        """
        if not trades:
            return pd.DataFrame()
        
        self.logger.info(f"Using {len(trades)} live trades as context, fetching market data for training...")
        
        # =====================================================================
        # SIMPLIFIED APPROACH: Just use recent market data
        # This avoids the complexity of converting trades and ensures
        # training data format matches prediction data format exactly
        # =====================================================================
        
        # Calculate data size based on trade count, but use MARKET DATA not trade-derived data
        # More trades = more confidence = can use more data
        # But cap to avoid overfitting
        if len(trades) >= 200:
            target_samples = 10000  # ~7 days of M1 data
        elif len(trades) >= 100:
            target_samples = 8000   # ~5.5 days
        elif len(trades) >= 50:
            target_samples = 6000   # ~4 days
        else:
            target_samples = 5000   # ~3.5 days (minimum for reliable training)
        
        self.logger.info(f"Target training samples: {target_samples} (based on {len(trades)} trades context)")
        
        try:
            # Fetch clean M1 market data
            m1_data = data_provider.get_m1_data(count=target_samples + 500)  # +500 for feature warmup
            
            if m1_data is None or m1_data.empty:
                self.logger.warning("Could not fetch M1 data for training")
                return pd.DataFrame()
            
            # Calculate all indicators - this is the SAME as what's used for prediction
            m1_data = data_provider.calculate_all_indicators(m1_data)
            m1_data = data_provider.create_ml_features(m1_data)
            
            # No need to add trade outcome scores - this was causing data quality issues
            # The model should learn from market patterns, not trade outcomes
            
            self.logger.info(f"Created training data with {len(m1_data)} samples from market data")
            return m1_data
            
        except Exception as e:
            self.logger.error(f"Error fetching market data for training: {e}")
            return pd.DataFrame()
    
    # ========================================
    # PERFORMANCE TRACKING
    # ========================================
    
    def track_prediction(self, timestamp, predicted_atr, predicted_regime, current_data):
        """
        Track ML prediction for later accuracy evaluation
        
        timestamp: prediction timestamp
        predicted_atr: predicted ATR value
        predicted_regime: predicted regime (TRENDING/SIDEWAYS)
        current_data: current market data
        """
        # Get current ATR if available
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        current_atr = current_data[atr_col].iloc[-1] if atr_col in current_data.columns else predicted_atr
        
        record = {
            'timestamp': timestamp.isoformat(),
            'predicted_atr': float(predicted_atr),
            'predicted_regime': predicted_regime,
            'current_price': float(current_data['close'].iloc[-1]),
            'current_atr': float(current_atr)
        }
        
        # Append to performance log
        with open(self.performance_log_path, 'a') as f:
            f.write(json.dumps(record) + '\n')
    
    def track_actual_result(self, original_timestamp, actual_atr, actual_regime):
        """
        Track actual result after prediction horizon
        
        This allows calculating prediction accuracy
        
        original_timestamp: timestamp of original prediction
        actual_atr: actual ATR observed after horizon
        actual_regime: actual regime observed
        """
        # Find matching prediction
        predictions = self._load_performance_log()
        
        for pred in predictions:
            pred_time = datetime.fromisoformat(pred['timestamp'])
            if abs((pred_time - original_timestamp).total_seconds()) < 300:  # 5 min tolerance
                pred['actual_atr'] = float(actual_atr)
                pred['actual_regime'] = actual_regime
                pred['atr_error'] = abs(pred['predicted_atr'] - actual_atr)
                pred['regime_correct'] = pred['predicted_regime'] == actual_regime
                break
        
        # Save updated log
        self._save_performance_log(predictions)
    
    def _get_recent_prediction_accuracy(self, days=5):
        """
        Calculate recent prediction accuracy
        
        days: number of days to look back (M1: shorter window)
        Returns: accuracy percentage or None if insufficient data
        """
        predictions = self._load_performance_log()
        
        if not predictions:
            return None
        
        # Filter recent predictions with actual results
        cutoff_time = datetime.now() - timedelta(days=days)
        recent = [
            p for p in predictions
            if 'actual_atr' in p and datetime.fromisoformat(p['timestamp']) >= cutoff_time
        ]
        
        if len(recent) < 20:  # M1: need more samples (higher trade frequency)
            return None
        
        # Calculate accuracy metrics
        regime_correct = sum(1 for p in recent if p.get('regime_correct', False))
        regime_accuracy = regime_correct / len(recent)
        
        # Calculate ATR MAPE (Mean Absolute Percentage Error)
        atr_mape = np.mean([
            abs(p['predicted_atr'] - p['actual_atr']) / p['actual_atr']
            for p in recent if p['actual_atr'] > 0
        ])
        
        # Combined accuracy score (higher is better)
        # Regime accuracy weighted 60%, ATR accuracy weighted 40%
        atr_accuracy = max(0, 1 - atr_mape)
        combined_accuracy = 0.6 * regime_accuracy + 0.4 * atr_accuracy
        
        self.logger.debug(
            f"Recent accuracy: Regime={regime_accuracy:.2%}, "
            f"ATR={atr_accuracy:.2%}, Combined={combined_accuracy:.2%}"
        )
        
        return combined_accuracy
    
    # ========================================
    # TRADE FEEDBACK LEARNING
    # ========================================
    
    def log_trade_outcome(self, trade_info):
        """
        Log completed trade for learning
        
        trade_info: dict with trade details
        {
            'timestamp': trade close time,
            'type': 'BUY' or 'SELL',
            'entry_price': entry price,
            'exit_price': exit price,
            'profit_pips': profit in pips,
            'outcome': 'WIN' or 'LOSS',
            'hold_time_minutes': holding duration,
            'regime': market regime at entry,
            'grid_step_used': grid step used,
            'tp_used': TP used
        }
        """
        record = {
            **trade_info,
            'timestamp': trade_info['timestamp'].isoformat() if isinstance(trade_info['timestamp'], datetime) else trade_info['timestamp']
        }
        
        # Append to trade feedback log
        with open(self.trade_feedback_path, 'a') as f:
            f.write(json.dumps(record) + '\n')
        
        self.logger.debug(f"Trade outcome logged: {record['outcome']}, {record['profit_pips']:.1f} pips")
    
    def get_adaptive_parameters(self):
        """
        Calculate adaptive parameters based on trade feedback
        
        Learns from recent trade performance to adjust:
        - Grid step multiplier
        - TP multiplier
        - Risk multiplier
        
        Returns: dict with adaptive multipliers
        """
        trades = self._load_trade_feedback(days=7)  # Last week (M1: shorter window)
        
        # Need minimum 30 trades for M1 statistical significance
        if len(trades) < 30:
            self.logger.debug(f"Insufficient trade history for adaptive parameters ({len(trades)}/30 trades)")
            return {
                'grid_step_multiplier': 1.0,
                'tp_multiplier': 1.0,
                'risk_multiplier': 1.0
            }
        
        # Calculate recent performance metrics
        win_rate = sum(1 for t in trades if t['outcome'] == 'WIN') / len(trades)
        avg_win_pips = np.mean([t['profit_pips'] for t in trades if t['outcome'] == 'WIN'])
        avg_loss_pips = abs(np.mean([t['profit_pips'] for t in trades if t['outcome'] == 'LOSS']))
        
        self.logger.info(f"Adaptive params based on {len(trades)} trades: Win rate={win_rate:.1%}")
        
        # Adaptive logic
        multipliers = {
            'grid_step_multiplier': 1.0,
            'tp_multiplier': 1.0,
            'risk_multiplier': 1.0
        }
        
        # M1: Conservative adaptive adjustments (small changes to avoid extreme values)
        # If win rate too low, increase grid step slightly (wait for better entries)
        if win_rate < 0.48:
            multipliers['grid_step_multiplier'] = 1.1
            self.logger.info(f"Low win rate ({win_rate:.1%}), increasing grid step by 10%")
        
        # If win rate high but small profits, increase TP slightly
        if win_rate > 0.58 and avg_win_pips < 25:
            multipliers['tp_multiplier'] = 1.15
            self.logger.info(f"High win rate but small profits, increasing TP by 15%")
        
        # If losing streak, reduce risk moderately (M1: check last 20 trades)
        recent_20 = trades[-20:]
        recent_losses = sum(1 for t in recent_20 if t['outcome'] == 'LOSS')
        if recent_losses >= 14:  # 14 out of 20 losses (70%)
            multipliers['risk_multiplier'] = 0.75
            self.logger.warning(f"Recent losing streak detected, reducing risk by 25%")
        
        return multipliers
    
    # ========================================
    # MODEL VERSIONING
    # ========================================
    
    def _backup_current_model(self):
        """Backup current model before retraining"""
        if not os.path.exists(config.MODEL_SAVE_PATH):
            self.logger.info("No existing model to backup")
            return None  # Return None to indicate no backup was made
        
        # Create versioned backup
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(self.model_version_dir, f"model_{timestamp}.pkl")
        backup_scaler_path = os.path.join(self.model_version_dir, f"scaler_{timestamp}.pkl")
        
        import shutil
        shutil.copy(config.MODEL_SAVE_PATH, backup_path)
        shutil.copy(config.SCALER_SAVE_PATH, backup_scaler_path)
        
        self.logger.info(f"Model backed up to {backup_path}")
        
        # Save current model metrics for rollback comparison
        # Load from the LATEST metrics file (saved after previous training)
        metrics_path = os.path.join(self.model_version_dir, f"metrics_{timestamp}.json")
        try:
            # Try to load the current model's metrics from retrain history
            current_metrics = self._get_current_model_metrics()
            if current_metrics:
                with open(metrics_path, 'w') as f:
                    json.dump(current_metrics, f, indent=2)
                self.logger.info(f"Model metrics backed up to {metrics_path}")
        except Exception as e:
            self.logger.warning(f"Could not save current metrics: {e}")
        
        return timestamp  # Return timestamp for reference
    
    def _get_current_model_metrics(self):
        """Get metrics of currently loaded model from retrain history"""
        try:
            if os.path.exists("logs/retrain_history.jsonl"):
                with open("logs/retrain_history.jsonl", 'r') as f:
                    lines = f.readlines()
                    if lines:
                        # Get most recent retrain event
                        last_event = json.loads(lines[-1])
                        return last_event.get('metrics', None)
        except Exception:
            pass
        return None
    
    def _rollback_to_previous_model(self, ml_predictor):
        """Rollback to most recent backup model"""
        # Find latest backup
        backups = sorted([
            f for f in os.listdir(self.model_version_dir)
            if f.startswith('model_') and f.endswith('.pkl')
        ], reverse=True)
        
        if not backups:
            self.logger.error("No backup models found for rollback")
            return False
        
        latest_backup = backups[0]
        timestamp = latest_backup.replace('model_', '').replace('.pkl', '')
        
        backup_model_path = os.path.join(self.model_version_dir, latest_backup)
        backup_scaler_path = os.path.join(self.model_version_dir, f"scaler_{timestamp}.pkl")
        
        import shutil
        shutil.copy(backup_model_path, config.MODEL_SAVE_PATH)
        shutil.copy(backup_scaler_path, config.SCALER_SAVE_PATH)
        
        # Reload model
        ml_predictor.load_model()
        
        self.logger.info(f"Rolled back to model version: {timestamp}")
        return True
    
    # ========================================
    # PERSISTENCE HELPERS
    # ========================================
    
    def _load_last_training_time(self):
        """Load timestamp of last training"""
        try:
            with open("logs/last_training_time.txt", 'r') as f:
                timestamp_str = f.read().strip()
                return datetime.fromisoformat(timestamp_str)
        except FileNotFoundError:
            return None
        except Exception as e:
            self.logger.warning(f"Could not load last training time: {e}")
            return None
    
    def _save_last_training_time(self):
        """Save timestamp of current training"""
        utils.ensure_directory_exists("logs/last_training_time.txt")
        with open("logs/last_training_time.txt", 'w') as f:
            f.write(self.last_training_time.isoformat())
    
    def _load_performance_log(self):
        """Load all performance tracking records"""
        if not os.path.exists(self.performance_log_path):
            return []
        
        records = []
        with open(self.performance_log_path, 'r') as f:
            for line in f:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        
        return records
    
    def _save_performance_log(self, records):
        """Save updated performance log"""
        with open(self.performance_log_path, 'w') as f:
            for record in records:
                f.write(json.dumps(record) + '\n')
    
    def _load_trade_feedback(self, days=14):
        """Load recent trade feedback records"""
        if not os.path.exists(self.trade_feedback_path):
            return []
        
        cutoff_time = datetime.now() - timedelta(days=days)
        trades = []
        
        with open(self.trade_feedback_path, 'r') as f:
            for line in f:
                try:
                    trade = json.loads(line)
                    trade_time = datetime.fromisoformat(trade['timestamp'])
                    if trade_time >= cutoff_time:
                        trades.append(trade)
                except (json.JSONDecodeError, KeyError):
                    continue
        
        return trades
    
    def _load_previous_model_metrics(self):
        """Load metrics from most recent model backup"""
        metrics_files = sorted([
            f for f in os.listdir(self.model_version_dir)
            if f.startswith('metrics_') and f.endswith('.json')
        ], reverse=True)
        
        if not metrics_files:
            return None
        
        try:
            with open(os.path.join(self.model_version_dir, metrics_files[0]), 'r') as f:
                return json.load(f)
        except Exception:
            return None
    
    def _log_retrain_event(self, metrics):
        """Log retrain event with metrics and save for rollback comparison"""
        event = {
            'timestamp': datetime.now().isoformat(),
            'event': 'model_retrain',
            'metrics': {k: float(v) if isinstance(v, (int, float, np.number)) else v 
                       for k, v in metrics.items()}
        }
        
        # Append to retrain history
        utils.ensure_directory_exists("logs/retrain_history.jsonl")
        with open("logs/retrain_history.jsonl", 'a') as f:
            f.write(json.dumps(event) + '\n')
        
        # Also save latest metrics separately for quick access
        try:
            with open("logs/latest_model_metrics.json", 'w') as f:
                json.dump(event['metrics'], f, indent=2)
        except Exception as e:
            self.logger.debug(f"Could not save latest metrics: {e}")


if __name__ == "__main__":
    print("Testing Learning Engine...")
    
    engine = LearningEngine()
    
    # Test retrain check
    print(f"\nShould retrain: {engine.should_retrain()}")
    
    # Test adaptive parameters
    params = engine.get_adaptive_parameters()
    print(f"\nAdaptive parameters: {params}")
    
    print("\n[OK] Learning Engine tested successfully")


# ========================================
# ADAPTIVE PARAMETER ENGINE
# Analyzes trade history and auto-tunes ALL bot parameters
# ========================================

class AdaptiveParameterEngine:
    """
    Adaptive Parameter Engine - ML-driven parameter optimization
    
    Analyzes live trade history to automatically determine:
    - Grid trading enabled/disabled per regime
    - SELL trading enabled/disabled
    - TF parameters (SL, TP, ADX threshold)
    - Session-based lot multipliers
    - Max positions per mode
    - And ALL other trading parameters
    
    This replaces hardcoded config values with data-driven decisions.
    
    Now supports HYBRID mode: Rule-based + Reinforcement Learning
    """
    
    def __init__(self, use_rl=True, online_learning_engine=None):
        """Initialize Adaptive Parameter Engine
        
        use_rl: Enable legacy Q-Learning RL (default True)
        online_learning_engine: External OnlineLearningEngine instance (avoids duplicate creation)
        """
        self.logger = logger
        self.cache = {}
        self.cache_expiry_minutes = 60  # Check every 60 minutes (but only recalc if data changed)
        self.last_calculation_time = None
        self.last_trade_count = 0  # Track trade count to detect new trades
        self.last_file_modified = None  # Track file modification time
        
        # Store analysis results
        self.analysis_results = {}
        
        # Balance tracking for profit calculation
        self.initial_balance = config.INITIAL_BALANCE
        self.current_balance = config.INITIAL_BALANCE
        
        # RL Integration (Legacy Q-Learning)
        self.use_rl = use_rl
        self.rl_optimizer = None
        self.rl_weight = 0.3  # 30% weight to RL, 70% to rule-based
        
        if self.use_rl:
            try:
                self.rl_optimizer = RLParameterOptimizer()
                # Train from history on first init
                self.rl_optimizer.train_from_history()
                self.logger.info("RL Optimizer integrated with Adaptive Engine")
            except Exception as e:
                self.logger.warning(f"RL Optimizer not available: {e}")
                self.rl_optimizer = None
        
        # ONLINE LEARNING ENGINE (NEW)
        # Use externally provided instance (single source of truth) or create new
        self.online_engine = online_learning_engine
        if self.online_engine is None and getattr(config, 'ONLINE_LEARNING_ENABLED', False):
            try:
                from online_learning_engine import OnlineLearningEngine
                self.online_engine = OnlineLearningEngine()
                self.logger.info("="*60)
                self.logger.info("ONLINE LEARNING ENGINE ACTIVATED")
                self.logger.info("="*60)
                # Load existing models if available
                self.online_engine.load_all_models()
            except Exception as e:
                self.logger.error(f"Failed to initialize Online Learning Engine: {e}")
                self.online_engine = None
        
        self.logger.info("Adaptive Parameter Engine initialized")
    
    def update_balance(self, current_balance, initial_balance=None):
        """
        Update balance for profit calculation
        
        current_balance: Current account balance
        initial_balance: Starting balance (optional, uses config if not set)
        """
        self.current_balance = current_balance
        if initial_balance is not None:
            self.initial_balance = initial_balance
    
    def get_profit_from_balance(self):
        """
        Calculate profit as the difference between current and initial balance
        This is more accurate than summing trade history as it includes:
        - Swaps, commissions, and other fees
        - Deposits/withdrawals adjustments (if initial_balance is set correctly)
        
        Returns: (profit_usd, profit_percent)
        """
        profit_usd = self.current_balance - self.initial_balance
        profit_percent = (profit_usd / self.initial_balance) * 100 if self.initial_balance > 0 else 0
        return profit_usd, profit_percent
    
    def _should_recalculate(self):
        """
        Check if recalculation is needed based on:
        1. No cache exists
        2. Trade history file was modified (new trades added)
        3. Cache expired (fallback)
        """
        import os
        
        # No cache - need to calculate
        if not self.cache or not self.last_calculation_time:
            return True
        
        # Check if trade history file was modified
        history_file = os.path.join("logs", "live_trade_history.csv")
        if os.path.exists(history_file):
            current_modified = os.path.getmtime(history_file)
            if self.last_file_modified is None or current_modified > self.last_file_modified:
                self.logger.info("Trade history file modified - recalculating adaptive params")
                return True
        
        # Fallback: cache expired (1 hour max)
        cache_age = (datetime.now() - self.last_calculation_time).total_seconds() / 60
        if cache_age >= self.cache_expiry_minutes:
            return True
        
        return False
    
    def get_adaptive_config(self, force_recalculate=False):
        """
        Get all adaptive parameters based on trade history analysis
        
        Returns a dict that can override config values dynamically.
        
        force_recalculate: If True, recalculate even if cache is valid
        Returns: dict with all adaptive parameters
        """
        import os
        
        # Check if recalculation is needed
        if not force_recalculate and not self._should_recalculate():
            return self.cache
        
        self.logger.info("=" * 60)
        self.logger.info("ADAPTIVE PARAMETER ENGINE - Analyzing trade history...")
        self.logger.info("=" * 60)
        
        # Load and analyze trade history
        analysis = self._analyze_trade_history()
        
        if analysis is None:
            self.logger.warning("Insufficient trade data, using SMART default parameters")
            return self._get_smart_default_params()
        
        # Calculate profit imbalance and profit factor first (updates analysis)
        imbalance_adj, profit_factor = self._detect_profit_imbalance(analysis)
        
        # Calculate rule-based adaptive parameters
        rule_params = self._calculate_adaptive_params(analysis)
        
        # ========================================
        # HYBRID: Combine Rule-Based + RL
        # ========================================
        if self.rl_optimizer is not None and self.use_rl:
            try:
                # Get current market state
                regime = analysis.get('last_regime', 'SIDEWAYS')
                session = analysis.get('last_session', 'US')
                volatility = analysis.get('volatility_percentile', 50)
                recent_pnl = analysis.get('recent_pnl', 0)
                
                # Get RL recommendations
                rl_params = self.rl_optimizer.get_optimal_params(
                    regime=regime,
                    session=session,
                    volatility_percentile=volatility,
                    recent_pnl=recent_pnl
                )
                
                # Blend rule-based and RL params
                params = self._blend_params(rule_params, rl_params)
                
                self.logger.info(f"HYBRID MODE: {int((1-self.rl_weight)*100)}% Rule + {int(self.rl_weight*100)}% RL")
                
            except Exception as e:
                self.logger.warning(f"RL blending failed, using rule-based only: {e}")
                params = rule_params
        else:
            params = rule_params
        
        # ========================================
        # ADD PERFORMANCE METRICS TO PARAMS FOR DASHBOARD
        # ========================================
        # Include key performance metrics from analysis in the returned params
        # This allows the dashboard to display comprehensive learning engine status
        # Get balance profit for the performance block (same calc as _calculate_adaptive_params)
        _bal_profit, _bal_profit_pct = self.get_profit_from_balance()
        params['_performance'] = {
            'total_trades': analysis.get('total_trades', 0),
            'total_profit': round(analysis.get('total_profit', 0), 2),
            'overall_win_rate': round(analysis.get('overall_win_rate', 0) * 100, 1),
            'tf_win_rate': round(analysis.get('tf', {}).get('win_rate', 0) * 100, 1),
            'grid_win_rate': round(analysis.get('grid', {}).get('win_rate', 0) * 100, 1),
            'tf_profit': round(analysis.get('tf', {}).get('profit', 0), 2),
            'grid_profit': round(analysis.get('grid', {}).get('profit', 0), 2),
            'buy_win_rate': round(analysis.get('buy', {}).get('win_rate', 0) * 100, 1),
            'sell_win_rate': round(analysis.get('sell', {}).get('win_rate', 0) * 100, 1),
            'avg_win_pips': round(analysis.get('avg_win_pips', 0), 1),
            'avg_loss_pips': round(analysis.get('avg_loss_pips', 0), 1),
            'balance_profit': round(_bal_profit, 2),
            'balance_profit_pct': round(_bal_profit_pct, 2),
            'recent_pnl': round(analysis.get('recent_pnl', 0), 2),
            'profit_factor': round(analysis.get('profit_factor', 1.0), 2) if 'profit_factor' in analysis else 1.0,
        }
        
        # Add regime performance breakdown if available
        if 'regimes' in analysis:
            params['_performance']['regimes'] = {}
            for regime, data in analysis['regimes'].items():
                params['_performance']['regimes'][regime] = {
                    'count': data.get('count', 0),
                    'profit': round(data.get('profit', 0), 2),
                    'win_rate': round(data.get('win_rate', 0) * 100, 1)
                }
        
        # Update cache and tracking
        self.cache = params
        self.last_calculation_time = datetime.now()
        self.analysis_results = analysis
        
        # Track file modification time for next check
        history_file = os.path.join("logs", "live_trade_history.csv")
        if os.path.exists(history_file):
            self.last_file_modified = os.path.getmtime(history_file)
        
        self._log_adaptive_params(params)
        
        return params
    
    def _blend_params(self, rule_params, rl_params):
        """
        Blend rule-based and RL parameters
        
        For boolean params: Use rule-based (more reliable)
        For numeric params: Weighted average
        """
        blended = dict(rule_params)  # Start with rule-based
        
        for key, rl_value in rl_params.items():
            if key not in rule_params:
                continue
            
            rule_value = rule_params[key]
            
            # Boolean params: prefer rule-based (more conservative)
            if isinstance(rule_value, bool):
                # Only override if RL is very confident (not exploring)
                if self.rl_optimizer.epsilon < 0.1:
                    blended[key] = rl_value
            
            # Numeric params: weighted average
            elif isinstance(rule_value, (int, float)) and isinstance(rl_value, (int, float)):
                blended_value = (1 - self.rl_weight) * rule_value + self.rl_weight * rl_value
                
                # Keep same type as rule_value
                if isinstance(rule_value, int):
                    blended[key] = int(round(blended_value))
                else:
                    blended[key] = blended_value
        
        return blended
    
    def record_trade_for_rl(self, state_info, params_used, profit):
        """
        Record a trade outcome for RL learning
        
        Call this after each trade closes to update RL agent
        """
        if self.rl_optimizer is not None:
            self.rl_optimizer.record_experience(state_info, params_used, profit)
    
    def get_rl_stats(self):
        """Get RL optimizer statistics"""
        if self.rl_optimizer is not None:
            return self.rl_optimizer.get_q_table_summary()
        return None
    
    # ========================================
    # INTELLIGENT DANGEROUS HOURS DETECTION
    # ========================================
    
    def _detect_dangerous_hours(self, hours_data, df=None):
        """
        Intelligent detection of dangerous trading hours
        
        Uses multiple criteria that adapt to market conditions:
        1. Absolute loss threshold (scales with account performance)
        2. Win rate threshold (relative to overall performance)
        3. Loss severity (average loss per trade in that hour)
        4. Consistency (multiple losing days in same hour)
        
        hours_data: dict with hour -> {count, profit, win_rate, avg_loss} 
        df: original DataFrame for additional analysis
        Returns: list of dangerous hours
        """
        dangerous_hours = []
        
        if not hours_data:
            return dangerous_hours
        
        # Calculate overall metrics for relative comparison
        all_profits = [data['profit'] for data in hours_data.values()]
        all_win_rates = [data['win_rate'] for data in hours_data.values()]
        
        if not all_profits:
            return dangerous_hours
        
        avg_hourly_profit = sum(all_profits) / len(all_profits)
        avg_win_rate = sum(all_win_rates) / len(all_win_rates)
        
        # Dynamic thresholds based on overall performance
        # FIXED: Lower thresholds for small accounts/datasets
        # If average hourly profit is -$20, then -$60 (3x worse) is dangerous
        loss_threshold = min(-30, avg_hourly_profit * 2)  # Reduced from -$100 to -$30
        win_rate_threshold = max(0.30, avg_win_rate - 0.10)  # 10% worse than average (was 15%)
        
        self.logger.debug(
            f"Dangerous hour detection: loss_threshold=${loss_threshold:.0f}, "
            f"win_rate_threshold={win_rate_threshold*100:.0f}%"
        )
        
        for hour, data in hours_data.items():
            hour_int = int(hour)
            profit = data.get('profit', 0)
            win_rate = data.get('win_rate', 0.5)
            trade_count = data.get('count', 0)
            avg_loss = data.get('avg_loss', 0)
            
            # Need minimum sample size (10 trades for statistical significance)
            if trade_count < 10:
                continue
            
            # Danger score: accumulate points for each risk factor
            danger_score = 0
            danger_reasons = []
            
            # Factor 1: Significant absolute loss
            if profit < loss_threshold:
                danger_score += 2
                danger_reasons.append(f"loss=${profit:.0f}")
            
            # Factor 2: Very low win rate
            if win_rate < win_rate_threshold:
                danger_score += 2
                danger_reasons.append(f"winrate={win_rate*100:.0f}%")
            
            # Factor 3: Severe average loss per losing trade
            if avg_loss < -15:  # Reduced from -$80 to -$15 for small lot sizes
                danger_score += 1
                danger_reasons.append(f"avg_loss=${avg_loss:.0f}")
            
            # Factor 4: Combination - moderate loss with poor win rate
            if profit < -20 and win_rate < 0.40:  # Loosened from -$50/0.35
                danger_score += 1
                danger_reasons.append("combo")
            
            # Factor 5: Only flag if BOTH significant loss AND very low win rate with enough trades
            if profit < -10 and win_rate < 0.25 and trade_count >= 10:
                danger_score += 1
                danger_reasons.append(f"loss+lowWR")
            
            # Factor 5: Check consistency across recent days (if df available)
            if df is not None and 'timestamp' in df.columns:
                try:
                    df_hour = df[pd.to_datetime(df['timestamp']).dt.hour == hour_int]
                    if len(df_hour) >= 3:
                        # Group by date and check how many days were losing
                        df_hour = df_hour.copy()
                        df_hour['date'] = pd.to_datetime(df_hour['timestamp']).dt.date
                        daily_pnl = df_hour.groupby('date')['profit_usd'].sum()
                        losing_days = (daily_pnl < 0).sum()
                        total_days = len(daily_pnl)
                        
                        if total_days >= 2 and losing_days / total_days >= 0.7:
                            danger_score += 1
                            danger_reasons.append(f"consistent({losing_days}/{total_days}days)")
                except Exception:
                    pass
            
            # Mark as dangerous if score >= 3 (balanced: avoid over-blocking)
            if danger_score >= 3:
                dangerous_hours.append(hour_int)
                self.logger.warning(
                    f"[!!!] DANGEROUS HOUR DETECTED: {hour_int}:00 - "
                    f"Score={danger_score}, Reasons: {', '.join(danger_reasons)}"
                )
            elif danger_score >= 2:
                self.logger.info(
                    f"[!] CAUTION HOUR: {hour_int}:00 - "
                    f"Score={danger_score}, Reasons: {', '.join(danger_reasons)}"
                )
        
        # Save detected dangerous hours to file for persistence
        self._save_dangerous_hours(dangerous_hours, hours_data)
        
        return sorted(dangerous_hours)
    
    def _save_dangerous_hours(self, dangerous_hours, hours_data):
        """
        Save detected dangerous hours with probation tracking
        
        Probation System:
        - Hours need to be dangerous for 2+ checks to be blocked
        - Hours need to show improvement for 3+ checks to be unblocked
        - This prevents flip-flopping due to random variance
        """
        try:
            save_path = "logs/dangerous_hours.json"
            utils.ensure_directory_exists(save_path)
            
            # Load existing data for probation tracking
            existing_data = {}
            if os.path.exists(save_path):
                try:
                    with open(save_path, 'r') as f:
                        existing_data = json.load(f)
                except:
                    pass
            
            # Get existing probation tracking
            probation_data = existing_data.get('probation', {})
            previous_blocked = set(existing_data.get('dangerous_hours', []))
            
            current_dangerous = set(dangerous_hours)
            final_blocked = set()
            
            for hour in range(24):
                hour_str = str(hour)
                if hour_str not in probation_data:
                    probation_data[hour_str] = {
                        'danger_count': 0,      # Consecutive dangerous checks
                        'safe_count': 0,        # Consecutive safe checks
                        'first_blocked': None,  # When first blocked
                        'currently_blocked': False
                    }
                
                prob = probation_data[hour_str]
                
                if hour in current_dangerous:
                    # Hour is currently dangerous
                    prob['danger_count'] += 1
                    prob['danger_count'] = min(prob['danger_count'], 10)  # Cap to prevent runaway ratchet
                    prob['safe_count'] = 0
                    
                    # Block after 2 consecutive dangerous checks (or if already blocked)
                    if prob['danger_count'] >= 2 or prob['currently_blocked']:
                        final_blocked.add(hour)
                        prob['currently_blocked'] = True
                        if not prob['first_blocked']:
                            prob['first_blocked'] = datetime.now().isoformat()
                else:
                    # Hour is currently safe
                    prob['safe_count'] += 1
                    prob['danger_count'] = 0
                    
                    # Keep blocked until 2 consecutive safe checks
                    if prob['currently_blocked']:
                        # Auto-expiry: unblock if blocked for too many days
                        if prob['first_blocked']:
                            try:
                                blocked_since = datetime.fromisoformat(prob['first_blocked'])
                                days_blocked = (datetime.now() - blocked_since).days
                                MAX_BLOCK_DAYS = getattr(config, 'DANGEROUS_HOURS_MAX_BLOCK_DAYS', 7)
                                if days_blocked >= MAX_BLOCK_DAYS:
                                    prob['currently_blocked'] = False
                                    prob['first_blocked'] = None
                                    prob['danger_count'] = 0
                                    self.logger.info(f"[✓] Hour {hour} AUTO-EXPIRED after {days_blocked} days blocked")
                                    continue
                            except Exception:
                                pass

                        if prob['safe_count'] >= 2:
                            # Hour has recovered - unblock!
                            prob['currently_blocked'] = False
                            prob['first_blocked'] = None
                            self.logger.info(f"[✓] Hour {hour} UNBLOCKED - showed improvement for {prob['safe_count']} consecutive checks")
                        else:
                            # Still in probation period
                            final_blocked.add(hour)
                            self.logger.debug(f"Hour {hour} in probation - {prob['safe_count']}/2 safe checks")
            
            # Apply MAX cap: limit total blocked hours to avoid over-trading suspension
            MAX_DANGEROUS_HOURS = getattr(config, 'MAX_DANGEROUS_HOURS', 4)
            if len(final_blocked) > MAX_DANGEROUS_HOURS:
                # Keep only the worst hours (by lowest profit)
                sorted_by_severity = sorted(
                    final_blocked,
                    key=lambda h: hours_data.get(str(h), {}).get('profit', 0)
                )
                final_blocked = set(sorted_by_severity[:MAX_DANGEROUS_HOURS])
                self.logger.warning(
                    f"Dangerous hours capped at {MAX_DANGEROUS_HOURS}: {sorted(final_blocked)}"
                )

            # Log changes
            newly_blocked = final_blocked - previous_blocked
            newly_unblocked = previous_blocked - final_blocked
            
            if newly_blocked:
                self.logger.warning(f"[!!!] NEWLY BLOCKED hours: {sorted(newly_blocked)}")
            if newly_unblocked:
                self.logger.info(f"[✓] UNBLOCKED hours: {sorted(newly_unblocked)}")
            
            save_data = {
                'dangerous_hours': sorted(list(final_blocked)),
                'last_updated': datetime.now().isoformat(),
                'hours_analysis': {str(h): d for h, d in hours_data.items()},
                'probation': probation_data,
            }
            
            with open(save_path, 'w') as f:
                json.dump(save_data, f, indent=2)
            
            self.logger.debug(f"Saved dangerous hours to {save_path}: {sorted(final_blocked)}")
        except Exception as e:
            self.logger.warning(f"Could not save dangerous hours: {e}")
    
    def _load_saved_dangerous_hours(self):
        """Load previously detected dangerous hours from file"""
        try:
            save_path = "logs/dangerous_hours.json"
            if not os.path.exists(save_path):
                return None
            
            with open(save_path, 'r') as f:
                data = json.load(f)
            
            # Check if data is still fresh (within 24 hours)
            last_updated = datetime.fromisoformat(data.get('last_updated', '2000-01-01'))
            hours_since_update = (datetime.now() - last_updated).total_seconds() / 3600
            
            if hours_since_update > 24:
                self.logger.info("Saved dangerous hours are stale (>24h), will re-analyze")
                return None
            
            return data.get('dangerous_hours', [])
        except Exception as e:
            self.logger.debug(f"Could not load saved dangerous hours: {e}")
            return None
    
    def _analyze_trade_history(self):
        """
        Analyze trade history to extract performance metrics
        
        Returns: dict with analysis results or None if insufficient data
        """
        try:
            # Load trade history from CSV
            import pandas as pd
            history_path = "logs/live_trade_history.csv"
            
            if not os.path.exists(history_path):
                self.logger.warning(f"Trade history not found: {history_path}")
                return None
            
            df = pd.read_csv(history_path)
            
            # Need minimum trades for statistical significance
            # REDUCED from 50 to 20 to fix Cold Start problem
            min_trades = 20
            if len(df) < min_trades:
                self.logger.warning(f"Insufficient trades: {len(df)}/{min_trades}")
                # Progressive fallback: use partial data if available
                if len(df) >= 10:
                    self.logger.info(f"Using PARTIAL adaptive mode with {len(df)} trades (limited confidence)")
                    min_trades = len(df)  # Continue with what we have
                else:
                    return None
            
            self.logger.info(f"Analyzing {len(df)} trades...")
            
            analysis = {
                'total_trades': len(df),
                'total_profit': df['profit_usd'].sum(),
                'overall_win_rate': len(df[df.outcome == 'WIN']) / len(df),
            }
            
            # ========================================
            # BY TRADE TYPE (TF vs Grid)
            # ========================================
            tf_trades = df[df.trade_type == 'TREND_FOLLOW']
            # Grid trades can be 'GRID' (new logger) or 'OTHER' (legacy)
            grid_trades = df[df.trade_type.isin(['GRID', 'OTHER'])]
            
            analysis['tf'] = {
                'count': len(tf_trades),
                'profit': tf_trades['profit_usd'].sum() if len(tf_trades) > 0 else 0,
                'win_rate': len(tf_trades[tf_trades.outcome == 'WIN']) / len(tf_trades) if len(tf_trades) > 0 else 0,
                'avg_profit': tf_trades['profit_usd'].mean() if len(tf_trades) > 0 else 0,
                'avg_loss': tf_trades[tf_trades.outcome == 'LOSS']['profit_usd'].mean() if len(tf_trades[tf_trades.outcome == 'LOSS']) > 0 else 0,
            }
            
            analysis['grid'] = {
                'count': len(grid_trades),
                'profit': grid_trades['profit_usd'].sum() if len(grid_trades) > 0 else 0,
                'win_rate': len(grid_trades[grid_trades.outcome == 'WIN']) / len(grid_trades) if len(grid_trades) > 0 else 0,
                'avg_profit': grid_trades['profit_usd'].mean() if len(grid_trades) > 0 else 0,
                'avg_loss': grid_trades[grid_trades.outcome == 'LOSS']['profit_usd'].mean() if len(grid_trades[grid_trades.outcome == 'LOSS']) > 0 else 0,
            }
            
            # ========================================
            # BY DIRECTION (BUY vs SELL)
            # ========================================
            buy_trades = df[df.type == 'BUY']
            sell_trades = df[df.type == 'SELL']
            
            analysis['buy'] = {
                'count': len(buy_trades),
                'profit': buy_trades['profit_usd'].sum() if len(buy_trades) > 0 else 0,
                'win_rate': len(buy_trades[buy_trades.outcome == 'WIN']) / len(buy_trades) if len(buy_trades) > 0 else 0,
            }
            
            analysis['sell'] = {
                'count': len(sell_trades),
                'profit': sell_trades['profit_usd'].sum() if len(sell_trades) > 0 else 0,
                'win_rate': len(sell_trades[sell_trades.outcome == 'WIN']) / len(sell_trades) if len(sell_trades) > 0 else 0,
            }
            
            # ========================================
            # BY REGIME
            # ========================================
            analysis['regimes'] = {}
            for regime in ['TRENDING', 'SIDEWAYS', 'MILD_TREND', 'PENDING_BREAKOUT', 'NOT_SPECIFIED', 'NOT_TRACKED']:
                regime_df = df[df.regime == regime]
                if len(regime_df) >= 5:  # Need at least 5 trades
                    analysis['regimes'][regime] = {
                        'count': len(regime_df),
                        'profit': regime_df['profit_usd'].sum(),
                        'win_rate': len(regime_df[regime_df.outcome == 'WIN']) / len(regime_df),
                        # Separate TF and Grid performance in this regime
                        'tf_profit': regime_df[regime_df.trade_type == 'TREND_FOLLOW']['profit_usd'].sum(),
                        'grid_profit': regime_df[regime_df.trade_type.isin(['GRID', 'OTHER'])]['profit_usd'].sum(),
                    }
            
            # ========================================
            # BY SESSION
            # ========================================
            analysis['sessions'] = {}
            for session in ['ASIA', 'EUROPE', 'EU-US OVERLAP', 'US']:
                session_df = df[df.session == session]
                if len(session_df) >= 5:
                    analysis['sessions'][session] = {
                        'count': len(session_df),
                        'profit': session_df['profit_usd'].sum(),
                        'win_rate': len(session_df[session_df.outcome == 'WIN']) / len(session_df),
                    }
            
            # ========================================
            # LOSS ANALYSIS
            # ========================================
            losses = df[df.outcome == 'LOSS']
            analysis['losses'] = {
                'count': len(losses),
                'total_loss': losses['profit_usd'].sum(),
                'avg_loss': losses['profit_usd'].mean() if len(losses) > 0 else 0,
                'max_loss': losses['profit_usd'].min() if len(losses) > 0 else 0,
                'big_losses_count': len(losses[losses.profit_usd < -50]),
                'big_losses_total': losses[losses.profit_usd < -50]['profit_usd'].sum(),
            }
            
            # ========================================
            # HOUR-BASED ANALYSIS (for Dangerous Hours Detection)
            # Automatically detect hours with high loss rates
            # ========================================
            analysis['hours'] = {}
            if 'timestamp' in df.columns:
                try:
                    df['hour'] = pd.to_datetime(df['timestamp']).dt.hour
                    for hour in range(24):
                        hour_df = df[df.hour == hour]
                        if len(hour_df) >= 3:  # Need at least 3 trades
                            hour_profit = hour_df['profit_usd'].sum()
                            hour_win_rate = len(hour_df[hour_df.outcome == 'WIN']) / len(hour_df)
                            hour_avg_loss = hour_df[hour_df.outcome == 'LOSS']['profit_usd'].mean() if len(hour_df[hour_df.outcome == 'LOSS']) > 0 else 0
                            
                            analysis['hours'][hour] = {
                                'count': len(hour_df),
                                'profit': hour_profit,
                                'win_rate': hour_win_rate,
                                'avg_loss': hour_avg_loss,
                                'loss_count': len(hour_df[hour_df.outcome == 'LOSS']),
                            }
                except Exception as e:
                    self.logger.debug(f"Could not analyze hourly data: {e}")
            
            # =====================================================================
            # INTELLIGENT DANGEROUS HOURS DETECTION
            # Uses multiple criteria to detect hours with high risk
            # Adapts to market changes automatically
            # =====================================================================
            dangerous_hours = self._detect_dangerous_hours(analysis.get('hours', {}), df)
            analysis['dangerous_hours'] = dangerous_hours
            
            # ========================================
            # RL CONTEXT (for hybrid mode)
            # ========================================
            # Get last known regime and session
            if 'regime' in df.columns and len(df) > 0:
                analysis['last_regime'] = df['regime'].iloc[-1]
            else:
                analysis['last_regime'] = 'SIDEWAYS'
            
            if 'session' in df.columns and len(df) > 0:
                analysis['last_session'] = df['session'].iloc[-1].replace('-', '_').replace(' ', '_')
            else:
                analysis['last_session'] = 'US'
            
            # Volatility percentile (estimate from profit variance)
            if len(df) > 10:
                profit_std = df['profit_usd'].std()
                # Rough mapping: $0-5 std = LOW, $5-15 = MEDIUM, $15+ = HIGH
                analysis['volatility_percentile'] = min(100, max(0, profit_std * 3))
            else:
                analysis['volatility_percentile'] = 50
            
            # Recent PnL (last 20 trades)
            recent_trades = df.tail(20)
            analysis['recent_pnl'] = recent_trades['profit_usd'].sum()
            
            # ========================================
            # AVG WIN/LOSS IN PIPS (for profit imbalance detection)
            # ========================================
            wins = df[df.outcome == 'WIN']
            losses_all = df[df.outcome == 'LOSS']
            analysis['avg_win_pips'] = wins['profit_pips'].mean() if len(wins) > 0 else 0
            analysis['avg_loss_pips'] = abs(losses_all['profit_pips'].mean()) if len(losses_all) > 0 else 0
            
            # Store dataframe for timing analysis (MFE/MAE)
            analysis['_trade_df'] = df
            
            return analysis
            
        except Exception as e:
            self.logger.error(f"Error analyzing trade history: {e}")
            return None
    
    def _detect_profit_imbalance(self, analysis):
        """
        Detect when win rate is high but profit per win is too low.
        Returns recommended adjustments for BE/Trailing settings.
        
        Problem: High win rate (~60-70%) with low avg win (~5-10 pips)
        because breakeven triggers too early, while avg loss is ~50 pips.
        Solution: Widen BE/TS settings when imbalance detected.
        
        Returns: (adjustments_dict, profit_factor)
        """
        avg_win = analysis.get('avg_win_pips', 10)
        avg_loss = abs(analysis.get('avg_loss_pips', 50))
        win_rate = analysis.get('overall_win_rate', 0.5)  # Use overall_win_rate instead
        
        # Calculate profit factor (should be > 1.0 for profitability)
        # Profit Factor = (Win Rate × Avg Win) / (Loss Rate × Avg Loss)
        if win_rate < 1.0 and avg_loss > 0:
            profit_factor = (win_rate * avg_win) / ((1 - win_rate) * avg_loss)
        else:
            profit_factor = 1.0  # Default
        
        # Store profit_factor in analysis for later use
        analysis['profit_factor'] = profit_factor
        
        adjustments = {}
        
        # CASE 1: High win rate, low profit per win -> Widen BE/TS
        # Avg win < 40% of avg loss indicates BE hitting too often
        if win_rate > 0.55 and avg_win < avg_loss * 0.4:
            adjustments['BREAKEVEN_TRIGGER_PIPS'] = 20  # 10 -> 20
            adjustments['BREAKEVEN_LOCK_PIPS'] = 10     # 5 -> 10
            adjustments['TRAILING_ACTIVATION_PIPS'] = 30  # 15 -> 30
            adjustments['reason'] = 'HIGH_WIN_LOW_PROFIT'
            
        # CASE 2: Moderate imbalance -> Moderate adjustment
        elif win_rate > 0.50 and avg_win < avg_loss * 0.6:
            adjustments['BREAKEVEN_TRIGGER_PIPS'] = 15
            adjustments['BREAKEVEN_LOCK_PIPS'] = 8
            adjustments['TRAILING_ACTIVATION_PIPS'] = 25
            adjustments['reason'] = 'MODERATE_IMBALANCE'
            
        # CASE 3: Healthy ratio -> Use defaults
        else:
            adjustments['reason'] = 'HEALTHY'
        
        return adjustments, profit_factor
    
    def _analyze_timing_issues(self, df):
        """
        Analyze MFE/MAE data to diagnose timing vs direction issues.
        
        Returns dict with:
          - diagnosis: 'GOOD' | 'SL_TOO_TIGHT' | 'EXIT_TOO_EARLY' | 'WRONG_DIRECTION'
          - metrics: supporting data (counts, percentages)
          - recommended_adjustments: parameter changes to fix issue
        
        Theory:
        - MFE (Max Favorable Excursion) = best profit during trade
        - MAE (Max Adverse Excursion) = worst loss during trade
        
        Diagnosis Logic:
        1. LOSS + MFE > 30 pips -> SL_TOO_TIGHT (correct direction, hit SL on ret race)
        2. LOSS + MFE < 5 pips -> WRONG_DIRECTION (never profitable)
        3. WIN + MFE > 3× profit -> EXIT_TOO_EARLY (closed before full move)
        4. Otherwise -> GOOD
        """
        diagnosis = {
            'diagnosis': 'GOOD',
            'metrics': {},
            'recommended_adjustments': {}
        }
        
        try:
            # Filter trades with MFE/MAE data (not None)
            trades_with_mfe = df[df['mfe_pips'].notna() & df['mae_pips'].notna()]
            
            if len(trades_with_mfe) < config.TIMING_ANALYSIS_MIN_TRADES:
                self.logger.debug(
                    f"Timing analysis skipped: only {len(trades_with_mfe)} trades "
                    f"with MFE/MAE data (need {config.TIMING_ANALYSIS_MIN_TRADES})"
                )
                return diagnosis
            
            # Separate LOSS and WIN trades
            losses_mfe = trades_with_mfe[trades_with_mfe['outcome'] == 'LOSS']
            wins_mfe = trades_with_mfe[trades_with_mfe['outcome'] == 'WIN']
            
            # Count timing issues
            sl_too_tight_count = len(losses_mfe[losses_mfe['mfe_pips'] > config.TIMING_SL_TIGHT_MFE_THRESHOLD])
            wrong_direction_count = len(losses_mfe[losses_mfe['mfe_pips'] < config.TIMING_WRONG_DIR_MFE_THRESHOLD])
            
            # For WIN trades, check if MFE >> final profit (exit too early)
            if len(wins_mfe) > 0:
                wins_mfe_copy = wins_mfe.copy()
                wins_mfe_copy['mfe_to_profit_ratio'] = wins_mfe_copy['mfe_pips'] / (wins_mfe_copy['profit_pips'] + 0.01)  # Avoid div by 0
                exit_too_early_count = len(wins_mfe_copy[wins_mfe_copy['mfe_to_profit_ratio'] > config.TIMING_EXIT_EARLY_RATIO])
                avg_capture_ratio = (wins_mfe_copy['profit_pips'] / (wins_mfe_copy['mfe_pips'] + 0.01)).mean()
            else:
                exit_too_early_count = 0
                avg_capture_ratio = 1.0
            
            total_losses = len(losses_mfe)
            total_wins = len(wins_mfe)
            
            # Calculate percentages
            sl_too_tight_pct = (sl_too_tight_count / total_losses * 100) if total_losses > 0 else 0
            wrong_direction_pct = (wrong_direction_count / total_losses * 100) if total_losses > 0 else 0
            exit_too_early_pct = (exit_too_early_count / total_wins * 100) if total_wins > 0 else 0
            
            # Store metrics
            diagnosis['metrics'] = {
                'total_trades_analyzed': len(trades_with_mfe),
                'sl_too_tight_count': sl_too_tight_count,
                'sl_too_tight_pct': round(sl_too_tight_pct, 1),
                'wrong_direction_count': wrong_direction_count,
                'wrong_direction_pct': round(wrong_direction_pct, 1),
                'exit_too_early_count': exit_too_early_count,
                'exit_too_early_pct': round(exit_too_early_pct, 1),
                'avg_capture_ratio': round(avg_capture_ratio, 2),  # 1.0 = perfect, 0.33 = captured 33%
            }
            
            # PRIORITY DIAGNOSIS (check in order of severity)
            # 1. SL Too Tight (most critical - losing correct trades)
            if sl_too_tight_pct >= config.TIMING_ACTION_THRESHOLD_PCT:
                diagnosis['diagnosis'] = 'SL_TOO_TIGHT'
                diagnosis['recommended_adjustments'] = {
                    'SL_ATR_MULTIPLIER_INCREMENT': config.TIMING_SL_BUFFER_INCREMENT,
                    'BREAKEVEN_TRIGGER_PIPS_INCREMENT': config.TIMING_BE_TRIGGER_INCREMENT,
                    'reason': f'{sl_too_tight_pct:.0f}% of losses had MFE \u003e {config.TIMING_SL_TIGHT_MFE_THRESHOLD} pips'
                }
            
            # 2. Exit Too Early (missing profits)
            elif exit_too_early_pct >= config.TIMING_ACTION_THRESHOLD_PCT:
                diagnosis['diagnosis'] = 'EXIT_TOO_EARLY'
                diagnosis['recommended_adjustments'] = {
                    'TRAILING_STOP_DISTANCE_PIPS_INCREMENT': config.TIMING_TRAILING_DISTANCE_INCREMENT,
                    'TRAILING_ACTIVATION_PIPS_INCREMENT': config.TIMING_TRAILING_ACTIVATION_INCREMENT,
                    'reason': f'{exit_too_early_pct:.0f}% of wins exited with \u003c{100/config.TIMING_EXIT_EARLY_RATIO:.0f}% of MFE'
                }
            
            # 3. Wrong Direction (entry filter issue)
            elif wrong_direction_pct >= config.TIMING_ACTION_THRESHOLD_PCT:
                diagnosis['diagnosis'] = 'WRONG_DIRECTION'
                diagnosis['recommended_adjustments'] = {
                    'ADAPTIVE_RSI_OVERSOLD_DECREMENT': config.TIMING_RSI_TIGHTEN_INCREMENT,  # Stricter entry
                    'ADAPTIVE_RSI_OVERBOUGHT_INCREMENT': config.TIMING_RSI_TIGHTEN_INCREMENT,
                    'reason': f'{wrong_direction_pct:.0f}% of losses never reached {config.TIMING_WRONG_DIR_MFE_THRESHOLD} pips profit'
                }
            
            # 4. Good execution
            else:
                diagnosis['diagnosis'] = 'GOOD'
                diagnosis['recommended_adjustments'] = {
                    'reason': 'No significant timing issues detected'
                }
            
            return diagnosis
            
        except Exception as e:
            self.logger.error(f"Error analyzing timing issues: {e}")
            return diagnosis
    
    def _calculate_adaptive_params(self, analysis):
        """
        Calculate adaptive parameters based on analysis
        
        This is the BRAIN of the adaptive system - makes decisions based on data.
        
        analysis: dict with trade analysis results
        Returns: dict with all adaptive parameters
        """
        params = {}
        
        # ========================================
        # GET BALANCE-BASED PROFIT FIRST (used for multiple decisions)
        # ========================================
        balance_profit, balance_profit_pct = self.get_profit_from_balance()
        
        # ========================================
        # 1. GRID TRADING PARAMETERS
        # ========================================
        grid_data = analysis.get('grid', {})
        grid_profit_history = grid_data.get('profit', 0)  # From trade history
        grid_win_rate = grid_data.get('win_rate', 0)
        
        # Use balance-based profit instead of trade history sum
        # If overall balance is profitable, don't disable grid even if grid history looks bad
        # This accounts for swaps, commissions, etc. that trade history may miss
        effective_grid_profit = balance_profit if balance_profit > 0 else grid_profit_history
        
        # Grid Enabled: Only if profitable OR win rate > 45%
        params['GRID_ENABLED'] = effective_grid_profit > -500 or grid_win_rate > 0.45
        
        # Grid per regime (still use history for regime-specific analysis)
        regimes = analysis.get('regimes', {})
        
        # SIDEWAYS: Enable if profitable or breakeven
        sideways_data = regimes.get('SIDEWAYS', {})
        params['GRID_SIDEWAYS_ENABLED'] = sideways_data.get('grid_profit', 0) >= -100
        
        # MILD_TREND: Enable only if profitable
        mild_trend_data = regimes.get('MILD_TREND', {})
        params['GRID_MILD_TREND_ENABLED'] = mild_trend_data.get('grid_profit', 0) > 0
        
        # ========================================
        # 2. SELL GRID DECISION
        # ========================================
        sell_data = analysis.get('sell', {})
        buy_data = analysis.get('buy', {})
        
        sell_profit = sell_data.get('profit', 0)
        buy_profit = buy_data.get('profit', 0)
        sell_win_rate = sell_data.get('win_rate', 0)
        
        # Disable SELL Grid if:
        # - SELL is losing significant money (< -500)
        # - OR SELL win rate is much lower than BUY (< 40%)
        # - AND BUY is profitable
        params['GRID_SELL_DISABLED'] = (
            (sell_profit < -500 or sell_win_rate < 0.40) and buy_profit > 0
        )
        
        # ========================================
        # 3. PENDING_BREAKOUT DECISION
        # ========================================
        pending_data = regimes.get('PENDING_BREAKOUT', {})
        pending_profit = pending_data.get('profit', 0)
        pending_count = pending_data.get('count', 0)
        
        # Disable if losing money with enough sample size
        params['PENDING_BREAKOUT_TRADE_ENABLED'] = not (
            pending_count >= 5 and pending_profit < -100
        )
        
        # ========================================
        # 4. TREND FOLLOWING PARAMETERS
        # ========================================
        tf_data = analysis.get('tf', {})
        tf_profit = tf_data.get('profit', 0)
        tf_win_rate = tf_data.get('win_rate', 0)
        tf_count = tf_data.get('count', 0)
        tf_avg_loss = abs(tf_data.get('avg_loss', 0))
        
        # TF ENABLED: Disable if losing significantly with enough sample size
        # This is a CRITICAL adaptive control - prevents continued losses in TF mode
        if tf_count >= 10 and tf_profit < -500:
            params['TREND_FOLLOW_ENABLED'] = False
            self.logger.warning(
                f"  TF DISABLED: TF profit=${tf_profit:.0f} (< -$500 with {tf_count} trades)"
            )
        elif tf_count >= 5 and tf_win_rate < 0.35:
            params['TREND_FOLLOW_ENABLED'] = False
            self.logger.warning(
                f"  TF DISABLED: TF win rate={tf_win_rate*100:.0f}% (< 35% with {tf_count} trades)"
            )
        else:
            params['TREND_FOLLOW_ENABLED'] = True
        
        # TF is profitable - increase max positions
        if tf_profit > 1000 and tf_win_rate > 0.45:
            params['MAX_TREND_FOLLOW_POSITIONS'] = 4
        elif tf_profit > 0:
            params['MAX_TREND_FOLLOW_POSITIONS'] = 3
        else:
            params['MAX_TREND_FOLLOW_POSITIONS'] = 2
        
        # TF Max Floating Loss - based on max loss observed
        max_tf_loss = analysis.get('losses', {}).get('max_loss', -500)
        # Set max floating loss to 60% of worst observed loss (in % terms, estimate)
        # Assuming $10k balance, -$500 loss = 5%
        estimated_loss_percent = abs(max_tf_loss) / 100  # Rough estimate
        params['TF_MAX_FLOATING_LOSS_PERCENT'] = min(10, max(3, estimated_loss_percent * 0.6))
        
        # TF ADX Threshold - higher if TF is not performing well
        if tf_win_rate > 0.55:
            params['TF_ADX_MIN_THRESHOLD'] = 23  # More aggressive
        elif tf_win_rate > 0.45:
            params['TF_ADX_MIN_THRESHOLD'] = 26  # Moderate
        else:
            params['TF_ADX_MIN_THRESHOLD'] = 30  # Conservative
        
        # ========================================
        # 4b. ADAPTIVE TF SL (MFE/MAE-based learning)
        # ========================================
        # Analyze TF trade MFE/MAE to find optimal SL multiplier
        # Extract recent TF trades from the analysis DataFrame
        trade_df = analysis.get('_trade_df')
        try:
            if trade_df is not None and not trade_df.empty and 'trade_type' in trade_df.columns:
                tf_recent = trade_df[trade_df['trade_type'] == 'TREND_FOLLOW'].to_dict('records')
            else:
                tf_recent = []
        except Exception:
            tf_recent = []
        tf_trades_with_mfe = [
            t for t in tf_recent
            if t.get('mfe_pips') and t.get('mae_pips')
            and not (np.isnan(t['mfe_pips']) or np.isnan(t['mae_pips']))
        ]
        if len(tf_trades_with_mfe) >= 10:
            avg_mae = np.mean([abs(t['mae_pips']) for t in tf_trades_with_mfe])
            avg_mfe = np.mean([t['mfe_pips'] for t in tf_trades_with_mfe])
            
            # If average MAE is much larger than current SL -> SL too tight (getting stopped out)
            # If average MAE is much smaller than SL -> SL too wide (unnecessary risk)
            current_sl_mult = getattr(config, 'TF_SL_ATR_MULTIPLIER', 1.0)
            
            # Calculate ideal SL from MAE: SL should cover ~80th percentile of MAE
            mae_values = sorted([abs(t['mae_pips']) for t in tf_trades_with_mfe])
            mae_p80 = mae_values[int(len(mae_values) * 0.8)]
            
            # Estimate ATR-based ideal multiplier (rough: assume ATR ≈ avg_mae / current_mult)
            if avg_mae > 0:
                # Simple heuristic: if many winning TF trades had MFE >> profit,
                # we're exiting too early. If many losers had low MFE, wrong direction.
                sl_tight_trades = sum(1 for t in tf_trades_with_mfe 
                                     if t.get('outcome') == 'LOSS' and t.get('mfe_pips', 0) > 30)
                sl_tight_ratio = sl_tight_trades / len(tf_trades_with_mfe)
                
                if sl_tight_ratio > 0.3:
                    # >30% of losses had good MFE -> SL too tight
                    new_mult = min(1.5, current_sl_mult + 0.15)
                    params['TF_SL_ATR_MULTIPLIER'] = new_mult
                    self.logger.warning(
                        f"  TF SL WIDENED: {sl_tight_ratio:.0%} of TF losses had MFE>30 -> "
                        f"ATR mult {current_sl_mult:.2f} -> {new_mult:.2f}"
                    )
                elif avg_mae < 20 and tf_win_rate > 0.5:
                    # Low MAE + decent WR -> can tighten SL
                    new_mult = max(0.6, current_sl_mult - 0.1)
                    params['TF_SL_ATR_MULTIPLIER'] = new_mult
                    self.logger.info(
                        f"  TF SL TIGHTENED: Low MAE={avg_mae:.0f} pips, WR={tf_win_rate:.0%} -> "
                        f"ATR mult {current_sl_mult:.2f} -> {new_mult:.2f}"
                    )
            
            self.logger.info(
                f"  TF MFE/MAE Analysis: AvgMFE={avg_mfe:.0f}, AvgMAE={avg_mae:.0f}, "
                f"MAE_P80={mae_p80:.0f}, Trades={len(tf_trades_with_mfe)}"
            )
        
        # TF Consecutive losses before pause
        if tf_win_rate > 0.5:
            params['TF_MAX_CONSECUTIVE_LOSSES'] = 3
        else:
            params['TF_MAX_CONSECUTIVE_LOSSES'] = 2
        
        # TF Pause duration
        params['TF_PAUSE_MINUTES'] = 30 if tf_profit > 0 else 60
        
        # ========================================
        # 5. SESSION LOT MULTIPLIERS
        # ========================================
        sessions = analysis.get('sessions', {})
        
        for session_name, session_data in sessions.items():
            profit = session_data.get('profit', 0)
            key = f'SESSION_{session_name.replace("-", "_").replace(" ", "_")}_LOT_MULTIPLIER'
            
            if profit > 500:
                params[key] = 1.2  # Profitable - increase lot
            elif profit > 0:
                params[key] = 1.0  # Breakeven - normal lot
            elif profit > -200:
                params[key] = 0.8  # Small loss - reduce lot
            else:
                params[key] = 0.6  # Significant loss - reduce lot significantly
        
        # ========================================
        # 6. GRID POSITION LIMITS
        # ========================================
        # Note: If grid is losing badly, we disable via GRID_ENABLED flag, not by setting positions to 0
        # Setting MAX_GRID_POSITIONS = 0 causes confusing "0/0" logs
        # Use effective_grid_profit (balance-based when profitable) for consistency
        if effective_grid_profit > 0:
            params['MAX_GRID_POSITIONS'] = 2
        elif effective_grid_profit > -500:
            params['MAX_GRID_POSITIONS'] = 1
        else:
            # Grid losing > $500: Keep at 1 but already disabled via GRID_ENABLED flag above
            params['MAX_GRID_POSITIONS'] = 1
            # Ensure GRID_ENABLED is False (should already be set, but explicit here)
            if params.get('GRID_ENABLED', True):
                params['GRID_ENABLED'] = False
                self.logger.warning(
                    f"  GRID DISABLED: Balance profit=${balance_profit:.0f}, "
                    f"History profit=${grid_profit_history:.0f} (< -$500). "
                    f"MAX_GRID_POSITIONS kept at 1 to avoid 0/0 logs."
                )
        
        # Log grid profit decision
        if balance_profit > 0 and grid_profit_history < -500:
            self.logger.info(
                f"  GRID OVERRIDE: History=${grid_profit_history:.0f} but Balance=${balance_profit:.0f} "
                f"-> Using balance profit (GRID remains enabled)"
            )
        
        # ========================================
        # 7. RISK PARAMETERS (using balance-based profit)
        # ========================================
        # Balance profit already calculated above
        overall_win_rate = analysis.get('overall_win_rate', 0)
        
        self.logger.info(
            f"  BALANCE PROFIT: ${balance_profit:,.2f} ({balance_profit_pct:+.1f}%) "
            f"[Initial: ${self.initial_balance:,.2f}, Current: ${self.current_balance:,.2f}]"
        )
        
        if balance_profit > 1000 and overall_win_rate > 0.45:
            params['RISK_MULTIPLIER'] = 1.1  # Slightly increase risk
        elif balance_profit < -500:
            params['RISK_MULTIPLIER'] = 0.7  # Reduce risk significantly
        else:
            params['RISK_MULTIPLIER'] = 1.0
        
        # ========================================
        # 8. TAKE PROFIT / STOP LOSS ADJUSTMENTS
        # ========================================
        avg_win = analysis.get('avg_win_pips', 20)
        avg_loss = analysis.get('avg_loss_pips', 15)
        
        # If average win is smaller than average loss, increase TP
        if avg_win < avg_loss * 0.8:
            params['TP_MULTIPLIER'] = 1.2
        else:
            params['TP_MULTIPLIER'] = 1.0
        
        # Retrieve profit factor (already calculated in get_adaptive_config)
        profit_factor = analysis.get('profit_factor', 1.0)
        imbalance_adj = self._get_imbalance_adjustments(analysis, profit_factor)
        
        if imbalance_adj.get('reason') != 'HEALTHY':
            params['BREAKEVEN_TRIGGER_PIPS'] = imbalance_adj.get('BREAKEVEN_TRIGGER_PIPS', 10)
            params['BREAKEVEN_LOCK_PIPS'] = imbalance_adj.get('BREAKEVEN_LOCK_PIPS', 5)
            params['TRAILING_ACTIVATION_PIPS'] = imbalance_adj.get('TRAILING_ACTIVATION_PIPS', 15)
            
            self.logger.warning(
                f"  PROFIT IMBALANCE DETECTED: AvgWin={avg_win:.1f} pips vs AvgLoss={avg_loss:.1f} pips "
                f"(WinRate={overall_win_rate*100:.0f}%, Factor={profit_factor:.2f}). "
                f"Widening BE to {params['BREAKEVEN_TRIGGER_PIPS']}p, TS to {params['TRAILING_ACTIVATION_PIPS']}p"
            )
        else:
            # Healthy ratio - use defaults from config
            self.logger.info(
                f"  PROFIT BALANCE HEALTHY: AvgWin={avg_win:.1f} pips vs AvgLoss={avg_loss:.1f} pips "
                f"(Factor={profit_factor:.2f}). Using default BE/TS settings."
            )
        
        # ========================================
        # 9. DANGEROUS HOURS (auto-detected from trade history)
        # ========================================
        dangerous_hours = analysis.get('dangerous_hours', [])
        if dangerous_hours:
            params['DANGEROUS_HOURS'] = dangerous_hours
            params['DANGEROUS_HOURS_ENABLED'] = True
            self.logger.info(f"  DANGEROUS_HOURS (auto-detected): {dangerous_hours}")
        else:
            params['DANGEROUS_HOURS'] = []
            params['DANGEROUS_HOURS_ENABLED'] = False
        
        # ========================================
        # 10. SELL DIRECTION SAFETY (based on SELL performance in TRENDING)
        # ========================================
        regimes = analysis.get('regimes', {})
        trending_data = regimes.get('TRENDING', {})
        
        # Check if SELL trades in TRENDING are losing money
        sell_data = analysis.get('sell', {})
        if sell_data.get('profit', 0) < -500 and sell_data.get('win_rate', 0) < 0.35:
            params['TF_SELL_DISABLED_IN_BULLISH'] = True
            self.logger.warning(
                f"  TF_SELL_DISABLED_IN_BULLISH: True (SELL profit=${sell_data.get('profit', 0):.2f})"
            )
        else:
            params['TF_SELL_DISABLED_IN_BULLISH'] = False
        
        # ========================================
        # 11. ADAPTIVE RSI/Z-SCORE THRESHOLDS (NEW)
        # Auto-adjust filter strictness based on performance
        # ========================================
        overall_win_rate = analysis.get('overall_win_rate', 0.5)
        total_profit = analysis.get('total_profit', 0)
        
        # If win rate is low, RELAX filters to get more entries
        # If win rate is high, can afford to be more STRICT for quality
        if overall_win_rate < 0.40:
            # Poor performance: Relax filters significantly
            params['ADAPTIVE_RSI_OVERSOLD'] = 48   # BUY when RSI < 48 (very relaxed)
            params['ADAPTIVE_RSI_OVERBOUGHT'] = 52  # SELL when RSI > 52 (very relaxed)
            params['ADAPTIVE_ZSCORE_THRESHOLD'] = 0.3  # |Z| > 0.3 (very easy to trigger)
            self.logger.info(
                f"  FILTERS RELAXED: Win rate={overall_win_rate:.1%} < 40% -> "
                f"RSI=[48,52], Z=0.3"
            )
        elif overall_win_rate < 0.50:
            # Moderate performance: Slightly relaxed filters
            params['ADAPTIVE_RSI_OVERSOLD'] = 45   # BUY when RSI < 45
            params['ADAPTIVE_RSI_OVERBOUGHT'] = 55  # SELL when RSI > 55
            params['ADAPTIVE_ZSCORE_THRESHOLD'] = 0.4  # |Z| > 0.4
            self.logger.info(
                f"  FILTERS MODERATE: Win rate={overall_win_rate:.1%} -> "
                f"RSI=[45,55], Z=0.4"
            )
        else:
            # Good performance: Standard/strict filters for quality entries
            params['ADAPTIVE_RSI_OVERSOLD'] = 40   # BUY when RSI < 40
            params['ADAPTIVE_RSI_OVERBOUGHT'] = 60  # SELL when RSI > 60
            params['ADAPTIVE_ZSCORE_THRESHOLD'] = 0.5  # |Z| > 0.5
            self.logger.info(
                f"  FILTERS STRICT: Win rate={overall_win_rate:.1%} >= 50% -> "
                f"RSI=[40,60], Z=0.5"
            )
        
        # Profit-based override: If losing badly, TIGHTEN filters (reduce trade frequency)
        # FIX: Previous logic RELAXED filters when losing -> made losses worse
        # New logic: When drawdown is severe, require stronger signals to enter
        if balance_profit < -1000:
            params['ADAPTIVE_RSI_OVERSOLD'] = 35   # Only BUY on strong pullback
            params['ADAPTIVE_RSI_OVERBOUGHT'] = 65  # Only SELL on strong bounce
            params['ADAPTIVE_ZSCORE_THRESHOLD'] = 0.8  # Require meaningful deviation
            self.logger.warning(
                f"  FILTERS EMERGENCY TIGHTENED: Balance P/L=${balance_profit:.0f} < -$1000 -> "
                f"RSI=[35,65], Z=0.8 (stricter to reduce bad entries)"
            )
        
        # ========================================
        # 12. TIMING DIAGNOSIS (MFE/MAE-based Auto-Fix)
        # ========================================
        timing_diagnosis = self._analyze_timing_issues(analysis.get('_trade_df'))
        
        if timing_diagnosis['diagnosis'] != 'GOOD':
            params['_timing_diagnosis'] = timing_diagnosis  # Expose for logging/dashboard
            
            self.logger.warning(
                f"  TIMING ISSUE DETECTED: {timing_diagnosis['diagnosis']} "
                f"({timing_diagnosis['recommended_adjustments'].get('reason', '')})"
            )
            
            # Apply auto-fix adjustments
            if timing_diagnosis['diagnosis'] == 'SL_TOO_TIGHT':
                # Widen SL and BE
                current_be_trigger = params.get('BREAKEVEN_TRIGGER_PIPS', config.BREAKEVEN_TRIGGER_PIPS)
                params['BREAKEVEN_TRIGGER_PIPS'] = current_be_trigger + config.TIMING_BE_TRIGGER_INCREMENT
                
                self.logger.warning(
                    f"    AUTO-FIX: BREAKEVEN_TRIGGER_PIPS {current_be_trigger} -> {params['BREAKEVEN_TRIGGER_PIPS']} "
                    f"(+{config.TIMING_BE_TRIGGER_INCREMENT} pips)"
                )
                # Note: SL_ATR_MULTIPLIER is a config constant, can't change dynamically here
                # But we log the recommendation for user to adjust config if needed
                self.logger.info(
                    f"    RECOMMENDATION: Consider increasing SL_ATR_MULTIPLIER in config.py "
                    f"by +{config.TIMING_SL_BUFFER_INCREMENT}"
                )
            
            elif timing_diagnosis['diagnosis'] == 'EXIT_TOO_EARLY':
                # Widen trailing stop
                current_trailing_dist = params.get('TRAILING_STOP_DISTANCE_PIPS', config.TRAILING_STOP_DISTANCE)
                current_trailing_act = params.get('TRAILING_ACTIVATION_PIPS', config.TRAILING_STOP_ACTIVATION_PIPS)
                
                params['TRAILING_STOP_DISTANCE_PIPS'] = current_trailing_dist + config.TIMING_TRAILING_DISTANCE_INCREMENT
                params['TRAILING_ACTIVATION_PIPS'] = current_trailing_act + config.TIMING_TRAILING_ACTIVATION_INCREMENT
                
                self.logger.warning(
                    f"    AUTO-FIX: TRAILING_DISTANCE {current_trailing_dist} -> {params['TRAILING_STOP_DISTANCE_PIPS']}, "
                    f"ACTIVATION {current_trailing_act} -> {params['TRAILING_ACTIVATION_PIPS']}"
                )
            
            elif timing_diagnosis['diagnosis'] == 'WRONG_DIRECTION':
                # Tighten entry filters (more conservative)
                current_rsi_os = params.get('ADAPTIVE_RSI_OVERSOLD', config.RSI_OVERSOLD)
                current_rsi_ob = params.get('ADAPTIVE_RSI_OVERBOUGHT', config.RSI_OVERBOUGHT)
                
                params['ADAPTIVE_RSI_OVERSOLD'] = max(30, current_rsi_os - config.TIMING_RSI_TIGHTEN_INCREMENT)
                params['ADAPTIVE_RSI_OVERBOUGHT'] = min(70, current_rsi_ob + config.TIMING_RSI_TIGHTEN_INCREMENT)
                
                self.logger.warning(
                    f"    AUTO-FIX: Tightening RSI filters -> "
                    f"RSI=[{params['ADAPTIVE_RSI_OVERSOLD']},{params['ADAPTIVE_RSI_OVERBOUGHT']}] "
                    f"(was [{current_rsi_os},{current_rsi_ob}])"
                )
        else:
            # Good timing - log metrics for visibility
            metrics = timing_diagnosis.get('metrics', {})
            if metrics.get('total_trades_analyzed', 0) > 0:
                self.logger.info(
                    f"  TIMING HEALTHY: Analyzed {metrics['total_trades_analyzed']} trades, "
                    f"Capture Ratio: {metrics.get('avg_capture_ratio', 0):.0%}"
                )
        
        return params
    
    def _get_imbalance_adjustments(self, analysis, profit_factor):
        """Get BE/TS adjustments based on profit imbalance (split from _detect_profit_imbalance)"""
        avg_win = analysis.get('avg_win_pips', 10)
        avg_loss = analysis.get('avg_loss_pips', 50)
        win_rate = analysis.get('overall_win_rate', 0.5)
        
        adjustments = {}
        
        # CASE 1: High win rate, low profit per win -> Widen BE/TS
        if win_rate > 0.55 and avg_win < avg_loss * 0.4:
            adjustments['BREAKEVEN_TRIGGER_PIPS'] = 20
            adjustments['BREAKEVEN_LOCK_PIPS'] = 10
            adjustments['TRAILING_ACTIVATION_PIPS'] = 30
            adjustments['reason'] = 'HIGH_WIN_LOW_PROFIT'
        # CASE 2: Moderate imbalance
        elif win_rate > 0.50 and avg_win < avg_loss * 0.6:
            adjustments['BREAKEVEN_TRIGGER_PIPS'] = 15
            adjustments['BREAKEVEN_LOCK_PIPS'] = 8
            adjustments['TRAILING_ACTIVATION_PIPS'] = 25
            adjustments['reason'] = 'MODERATE_IMBALANCE'
        else:
            adjustments['reason'] = 'HEALTHY'
        
        return adjustments
    
    def _get_default_params(self):
        """Get default parameters when analysis is not available"""
        return {
            'GRID_ENABLED': True,
            'GRID_SIDEWAYS_ENABLED': True,
            'GRID_MILD_TREND_ENABLED': True,
            'GRID_SELL_DISABLED': False,
            'PENDING_BREAKOUT_TRADE_ENABLED': True,
            'MAX_TREND_FOLLOW_POSITIONS': 2,
            'MAX_GRID_POSITIONS': 2,
            'TF_MAX_FLOATING_LOSS_PERCENT': 10.0,
            'TF_ADX_MIN_THRESHOLD': 25,
            'TF_MAX_CONSECUTIVE_LOSSES': 3,
            'TF_PAUSE_MINUTES': 30,
            'RISK_MULTIPLIER': 1.0,
            'TP_MULTIPLIER': 1.0,
            # New parameters for safety improvements
            'DANGEROUS_HOURS': [],
            'DANGEROUS_HOURS_ENABLED': False,
            'TF_SELL_DISABLED_IN_BULLISH': False,
            # Adaptive RSI/Z thresholds (NEW) - relaxed defaults for more entries
            'ADAPTIVE_RSI_OVERSOLD': 45,
            'ADAPTIVE_RSI_OVERBOUGHT': 55,
            'ADAPTIVE_ZSCORE_THRESHOLD': 0.4,
        }
    
    def _get_smart_default_params(self):
        """
        Get SMART default parameters during cold start period
        
        Uses ACTUAL market volatility (ATR) to set safer SL/TP instead of
        hardcoded values that don't match current market conditions.
        
        This fixes the 'Cold Start' problem where bot uses static 50-pip SL
        while actual ATR is 96 pips, causing instant stop-outs.
        """
        params = self._get_default_params()
        
        # Add volatility-aware defaults
        params['USE_ACTUAL_ATR_FOR_SL'] = True  # Force using actual ATR for SL calculation
        params['SL_ATR_MULTIPLIER'] = 1.5       # SL = 1.5x current ATR (provides breathing room)
        params['TP_ATR_MULTIPLIER'] = 2.0       # TP = 2.0x current ATR (1:1.33 R:R)
        params['GRID_STEP_ATR_MULTIPLIER'] = 0.8  # Grid step = 0.8x ATR
        
        # More conservative during cold start
        params['MAX_GRID_POSITIONS'] = 1        # Only 1 Grid position during cold start
        params['MAX_TREND_FOLLOW_POSITIONS'] = 1  # Only 1 TF position
        params['RISK_MULTIPLIER'] = 0.5         # Half position size for safety
        
        self.logger.warning(
            "SMART DEFAULT MODE: Using ATR-based SL/TP instead of fixed values. "
            "SL=1.5×ATR, TP=2.0×ATR, reduced position sizes."
        )
        
        return params
    
    def _log_adaptive_params(self, params):
        """Log calculated adaptive parameters"""
        self.logger.info("=" * 60)
        self.logger.info("ADAPTIVE PARAMETERS (Data-Driven):")
        self.logger.info("=" * 60)
        
        # Grid settings
        self.logger.info(f"  GRID_ENABLED: {params.get('GRID_ENABLED', 'N/A')}")
        self.logger.info(f"  GRID_SELL_DISABLED: {params.get('GRID_SELL_DISABLED', 'N/A')}")
        self.logger.info(f"  GRID_MILD_TREND_ENABLED: {params.get('GRID_MILD_TREND_ENABLED', 'N/A')}")
        self.logger.info(f"  MAX_GRID_POSITIONS: {params.get('MAX_GRID_POSITIONS', 'N/A')}")
        
        # TF settings
        self.logger.info(f"  MAX_TF_POSITIONS: {params.get('MAX_TREND_FOLLOW_POSITIONS', 'N/A')}")
        self.logger.info(f"  TF_ADX_MIN_THRESHOLD: {params.get('TF_ADX_MIN_THRESHOLD', 'N/A')}")
        self.logger.info(f"  TF_MAX_FLOATING_LOSS: {params.get('TF_MAX_FLOATING_LOSS_PERCENT', 'N/A')}%")
        self.logger.info(f"  TF_SELL_DISABLED_IN_BULLISH: {params.get('TF_SELL_DISABLED_IN_BULLISH', 'N/A')}")
        
        # Dangerous hours (auto-detected)
        dangerous_hours = params.get('DANGEROUS_HOURS', [])
        if dangerous_hours:
            self.logger.warning(f"  DANGEROUS_HOURS: {dangerous_hours} (auto-detected from losses)")
        else:
            self.logger.info(f"  DANGEROUS_HOURS: None detected")
        
        # Session multipliers
        for key, value in params.items():
            if 'SESSION_' in key and 'MULTIPLIER' in key:
                self.logger.info(f"  {key}: {value}")
        
        # Risk
        self.logger.info(f"  RISK_MULTIPLIER: {params.get('RISK_MULTIPLIER', 'N/A')}")
        
        # Adaptive RSI/Z thresholds (NEW)
        self.logger.info(
            f"  ADAPTIVE FILTERS: RSI=[{params.get('ADAPTIVE_RSI_OVERSOLD', 'N/A')},"
            f"{params.get('ADAPTIVE_RSI_OVERBOUGHT', 'N/A')}], "
            f"Z-Threshold={params.get('ADAPTIVE_ZSCORE_THRESHOLD', 'N/A')}"
        )
        self.logger.info("=" * 60)
    
    def get_param(self, param_name, default=None):
        """
        Get a specific adaptive parameter
        
        param_name: Parameter name (e.g., 'GRID_SELL_DISABLED')
        default: Default value if parameter not found
        Returns: Parameter value
        """
        params = self.get_adaptive_config()
        return params.get(param_name, default)


# Singleton instance
_adaptive_engine = None

def get_adaptive_engine(online_learning_engine=None):
    """Get or create AdaptiveParameterEngine singleton
    
    online_learning_engine: OnlineLearningEngine instance (optional, injected once)
    """
    global _adaptive_engine
    if _adaptive_engine is None:
        _adaptive_engine = AdaptiveParameterEngine(online_learning_engine=online_learning_engine)
    elif online_learning_engine is not None and _adaptive_engine.online_engine is None:
        # Late injection of online engine into existing singleton
        _adaptive_engine.online_engine = online_learning_engine
        logger.info("Online Learning Engine injected into existing Adaptive Engine")
    return _adaptive_engine


# ========================================
# REINFORCEMENT LEARNING PARAMETER OPTIMIZER
# ========================================

class RLParameterOptimizer:
    """
    Reinforcement Learning Agent for Parameter Optimization
    
    Uses Policy Gradient / REINFORCE algorithm to learn optimal trading parameters
    from trade outcomes (profit/loss).
    
    State: Market conditions (regime, session, volatility, recent performance)
    Actions: Parameter adjustments (grid_enabled, sell_disabled, lot_multiplier, etc.)
    Reward: Profit from trades
    
    The agent learns which parameter configurations work best in different market states.
    """
    
    def __init__(self, model_path="models/rl_optimizer.json"):
        """Initialize RL Parameter Optimizer"""
        self.logger = logger
        self.model_path = model_path
        
        # ========================================
        # STATE SPACE DEFINITION
        # ========================================
        # Discrete states for simplicity
        self.regimes = ['SIDEWAYS', 'MILD_TREND', 'TRENDING', 'STRONG_TREND', 'PENDING_BREAKOUT']
        self.sessions = ['ASIA', 'EUROPE', 'EU_US_OVERLAP', 'US', 'LATE_US']
        self.volatility_levels = ['LOW', 'MEDIUM', 'HIGH']
        self.performance_states = ['WINNING', 'LOSING', 'NEUTRAL']
        
        # ========================================
        # ACTION SPACE DEFINITION
        # ========================================
        # Each parameter is a discrete action
        self.action_space = {
            'GRID_ENABLED': [True, False],
            'GRID_SELL_DISABLED': [True, False],
            'MAX_GRID_POSITIONS': [0, 1, 2, 3],
            'MAX_TF_POSITIONS': [1, 2, 3, 4, 5],
            'TF_ADX_MIN_THRESHOLD': [20, 23, 25, 28, 30, 35],
            'LOT_MULTIPLIER': [0.5, 0.7, 0.8, 1.0, 1.2, 1.5],
            'RISK_MULTIPLIER': [0.5, 0.7, 0.8, 1.0, 1.2],
        }
        
        # ========================================
        # Q-TABLE / POLICY
        # ========================================
        # Q-Table: maps (state, action) -> expected reward
        # State is encoded as a tuple (regime, session, volatility, performance)
        self.q_table = {}
        
        # ========================================
        # HYPERPARAMETERS
        # ========================================
        self.learning_rate = 0.1  # Alpha: how fast to learn
        self.discount_factor = 0.95  # Gamma: importance of future rewards
        self.epsilon = 0.2  # Exploration rate (20% random actions)
        self.epsilon_decay = 0.995  # Decay exploration over time
        self.min_epsilon = 0.05  # Minimum exploration
        
        # ========================================
        # EXPERIENCE BUFFER
        # ========================================
        self.experience_buffer = []  # Store (state, action, reward) tuples
        self.max_buffer_size = 1000
        
        # Training stats
        self.total_episodes = 0
        self.total_reward = 0
        self.best_params = {}
        
        # Load existing model if available
        self._load_model()
        
        self.logger.info("RL Parameter Optimizer initialized")
    
    def _encode_state(self, regime, session, volatility_percentile, recent_pnl):
        """
        Encode market state into a discrete tuple
        
        regime: Current market regime
        session: Current trading session
        volatility_percentile: ATR percentile (0-100)
        recent_pnl: Recent profit/loss
        Returns: state tuple
        """
        # Classify volatility
        if volatility_percentile < 30:
            vol_level = 'LOW'
        elif volatility_percentile < 70:
            vol_level = 'MEDIUM'
        else:
            vol_level = 'HIGH'
        
        # Classify performance
        if recent_pnl > 50:
            perf_state = 'WINNING'
        elif recent_pnl < -50:
            perf_state = 'LOSING'
        else:
            perf_state = 'NEUTRAL'
        
        return (regime, session, vol_level, perf_state)
    
    def _get_state_key(self, state):
        """Convert state tuple to string key for Q-table"""
        return f"{state[0]}|{state[1]}|{state[2]}|{state[3]}"
    
    def _initialize_state_actions(self, state_key):
        """Initialize Q-values for a new state"""
        if state_key not in self.q_table:
            self.q_table[state_key] = {}
            # Initialize all actions with 0 value
            for param, values in self.action_space.items():
                for value in values:
                    action_key = f"{param}={value}"
                    self.q_table[state_key][action_key] = 0.0
    
    def get_optimal_params(self, regime='SIDEWAYS', session='US', volatility_percentile=50, recent_pnl=0):
        """
        Get optimal parameters for current market state using RL policy
        
        Uses epsilon-greedy: mostly exploit (use best known), sometimes explore (random)
        
        Returns: dict with optimal parameter values
        """
        state = self._encode_state(regime, session, volatility_percentile, recent_pnl)
        state_key = self._get_state_key(state)
        
        self._initialize_state_actions(state_key)
        
        optimal_params = {}
        
        for param, possible_values in self.action_space.items():
            # Epsilon-greedy selection
            if np.random.random() < self.epsilon:
                # EXPLORE: Random action
                value = np.random.choice(possible_values)
            else:
                # EXPLOIT: Best known action
                best_value = None
                best_q = float('-inf')
                
                for value in possible_values:
                    action_key = f"{param}={value}"
                    q_value = self.q_table[state_key].get(action_key, 0)
                    if q_value > best_q:
                        best_q = q_value
                        best_value = value
                
                value = best_value if best_value is not None else possible_values[0]
            
            optimal_params[param] = value
        
        return optimal_params
    
    def record_experience(self, state_info, params_used, profit):
        """
        Record a trading experience (for learning)
        
        state_info: dict with regime, session, volatility, recent_pnl
        params_used: dict of parameter values used
        profit: Profit/loss from the trade
        """
        state = self._encode_state(
            state_info.get('regime', 'SIDEWAYS'),
            state_info.get('session', 'US'),
            state_info.get('volatility_percentile', 50),
            state_info.get('recent_pnl', 0)
        )
        
        experience = {
            'state': state,
            'params': params_used,
            'reward': profit,
            'timestamp': datetime.now().isoformat()
        }
        
        self.experience_buffer.append(experience)
        
        # Limit buffer size
        if len(self.experience_buffer) > self.max_buffer_size:
            self.experience_buffer = self.experience_buffer[-self.max_buffer_size:]
        
        # Learn from this experience immediately
        self._update_q_values(state, params_used, profit)
    
    def _update_q_values(self, state, params_used, reward):
        """
        Update Q-values using Q-learning update rule
        
        Q(s,a) = Q(s,a) + alpha * (reward - Q(s,a))
        
        Simplified: no next state since each trade is independent
        """
        state_key = self._get_state_key(state)
        self._initialize_state_actions(state_key)
        
        # Update Q-value for each parameter used
        for param, value in params_used.items():
            if param in self.action_space:
                action_key = f"{param}={value}"
                
                old_q = self.q_table[state_key].get(action_key, 0)
                
                # Q-learning update
                new_q = old_q + self.learning_rate * (reward - old_q)
                
                self.q_table[state_key][action_key] = new_q
        
        # Update stats
        self.total_episodes += 1
        self.total_reward += reward
        
        # Decay epsilon (explore less over time)
        self.epsilon = max(self.min_epsilon, self.epsilon * self.epsilon_decay)
    
    def train_from_history(self, trade_history_path="logs/live_trade_history.csv"):
        """
        Train RL agent from historical trade data
        
        This is offline training using past trades
        """
        try:
            import pandas as pd
            
            if not os.path.exists(trade_history_path):
                self.logger.warning(f"Trade history not found: {trade_history_path}")
                return False
            
            df = pd.read_csv(trade_history_path)
            
            if len(df) < 50:
                self.logger.warning("Not enough trades for RL training")
                return False
            
            self.logger.info(f"Training RL agent from {len(df)} trades...")
            
            # Process each trade as an experience
            for idx, trade in df.iterrows():
                # Extract state info
                state_info = {
                    'regime': trade.get('regime', 'SIDEWAYS'),
                    'session': self._detect_session(trade.get('entry_time', '')),
                    'volatility_percentile': 50,  # Default (we don't have this in history)
                    'recent_pnl': 0  # Will accumulate
                }
                
                # Infer params used from trade
                params_used = self._infer_params_from_trade(trade)
                
                # Reward = profit
                reward = trade.get('profit_usd', 0)
                
                # Record and learn
                state = self._encode_state(
                    state_info['regime'],
                    state_info['session'],
                    state_info['volatility_percentile'],
                    state_info['recent_pnl']
                )
                
                self._update_q_values(state, params_used, reward)
            
            self.logger.info(f"RL training complete. Total reward: ${self.total_reward:.2f}")
            self.logger.info(f"Episodes: {self.total_episodes}, Epsilon: {self.epsilon:.3f}")
            
            # Save model
            self._save_model()
            
            return True
            
        except Exception as e:
            self.logger.error(f"RL training failed: {e}")
            return False
    
    def _detect_session(self, time_str):
        """Detect trading session from time string"""
        try:
            if isinstance(time_str, str) and len(time_str) > 10:
                hour = int(time_str[11:13])
            else:
                return 'US'
            
            # UTC hours (approximate)
            if 0 <= hour < 7:
                return 'ASIA'
            elif 7 <= hour < 12:
                return 'EUROPE'
            elif 12 <= hour < 15:
                return 'EU_US_OVERLAP'
            elif 15 <= hour < 21:
                return 'US'
            else:
                return 'LATE_US'
        except:
            return 'US'
    
    def _infer_params_from_trade(self, trade):
        """Infer what parameters were likely used for this trade"""
        params = {}
        
        trade_type = trade.get('trade_type', 'OTHER')
        direction = trade.get('type', 'BUY')
        
        # Grid or TF
        if trade_type == 'TREND_FOLLOW':
            params['GRID_ENABLED'] = False
            params['MAX_TF_POSITIONS'] = 2  # Default
        else:
            params['GRID_ENABLED'] = True
            params['MAX_GRID_POSITIONS'] = 2  # Default
        
        # SELL disabled?
        if direction == 'SELL':
            params['GRID_SELL_DISABLED'] = False
        
        # Default others
        params['LOT_MULTIPLIER'] = 1.0
        params['RISK_MULTIPLIER'] = 1.0
        params['TF_ADX_MIN_THRESHOLD'] = 25
        
        return params
    
    def get_best_params_for_regime(self, regime):
        """
        Get the best performing parameters for a specific regime
        Based on historical Q-values
        """
        best_params = {}
        best_total_q = float('-inf')
        
        # Search all states with this regime
        for state_key, actions in self.q_table.items():
            if regime in state_key:
                total_q = sum(actions.values())
                if total_q > best_total_q:
                    best_total_q = total_q
                    
                    # Extract best action for each param
                    for param, values in self.action_space.items():
                        best_value = None
                        best_q = float('-inf')
                        for value in values:
                            action_key = f"{param}={value}"
                            q = actions.get(action_key, 0)
                            if q > best_q:
                                best_q = q
                                best_value = value
                        if best_value is not None:
                            best_params[param] = best_value
        
        return best_params if best_params else None
    
    def _save_model(self):
        """Save Q-table and stats to file"""
        try:
            utils.ensure_directory_exists(self.model_path)
            
            model_data = {
                'q_table': self.q_table,
                'epsilon': self.epsilon,
                'total_episodes': self.total_episodes,
                'total_reward': self.total_reward,
                'experience_count': len(self.experience_buffer),
                'saved_at': datetime.now().isoformat()
            }
            
            with open(self.model_path, 'w') as f:
                json.dump(model_data, f, indent=2)
            
            self.logger.info(f"RL model saved to {self.model_path}")
            
        except Exception as e:
            self.logger.error(f"Failed to save RL model: {e}")
    
    def _load_model(self):
        """Load Q-table and stats from file"""
        try:
            if os.path.exists(self.model_path):
                with open(self.model_path, 'r') as f:
                    model_data = json.load(f)
                
                self.q_table = model_data.get('q_table', {})
                self.epsilon = model_data.get('epsilon', 0.2)
                self.total_episodes = model_data.get('total_episodes', 0)
                self.total_reward = model_data.get('total_reward', 0)
                
                self.logger.info(f"RL model loaded: {self.total_episodes} episodes, ${self.total_reward:.2f} total reward")
                
        except Exception as e:
            self.logger.warning(f"Could not load RL model: {e}")
    
    def get_q_table_summary(self):
        """Get summary of Q-table for analysis"""
        summary = {
            'num_states': len(self.q_table),
            'total_episodes': self.total_episodes,
            'total_reward': self.total_reward,
            'epsilon': self.epsilon,
            'top_states': []
        }
        
        # Find top performing states
        state_rewards = []
        for state_key, actions in self.q_table.items():
            avg_q = np.mean(list(actions.values())) if actions else 0
            state_rewards.append((state_key, avg_q))
        
        state_rewards.sort(key=lambda x: x[1], reverse=True)
        summary['top_states'] = state_rewards[:5]
        
        return summary


# Singleton for RL optimizer
_rl_optimizer = None

def get_rl_optimizer():
    """Get or create RLParameterOptimizer singleton"""
    global _rl_optimizer
    if _rl_optimizer is None:
        _rl_optimizer = RLParameterOptimizer()
    return _rl_optimizer
