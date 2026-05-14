"""
Adaptive M1 Gold Grid Bot - Main Entry Point
Toggle between BACKTEST and LIVE modes
"""

import argparse
import sys
from datetime import datetime
import time
import config
import utils
from backtester_engine import Backtester
from execution_mt5 import MT5Executor, ManualOrderProtector
from data_provider import DataProvider
from risk_manager import RiskManager
from ml_regime import MLRegimePredictor, get_ml_predictor
from strategy_logic import GridStrategy
from news_filter import NewsFilter
from learning_engine import LearningEngine
from basket_manager import BasketManager
from trade_history_logger import get_trade_logger, log_closed_position
from state_manager import get_state_manager
from cloud_reporter import get_cloud_reporter, BotStatusPayload
from dotenv import load_dotenv

# Load environment variables for cloud reporting
load_dotenv()

logger = utils.setup_logging()

# ========================================
# EXIT CODES - Used by run_bot.py to decide restart behavior
# ========================================
EXIT_CODE_SUCCESS = 0              # Normal exit, no restart needed
EXIT_CODE_ERROR = 1                # Error occurred, restart recommended
EXIT_CODE_EQUITY_STOP = 10         # Equity stop triggered, NO restart
EXIT_CODE_USER_STOP = 11           # User initiated stop (Ctrl+C), NO restart
EXIT_CODE_INTENTIONAL = 12         # Bot intentionally stopped, NO restart
EXIT_CODE_MT5_CONNECTION = 20      # MT5 connection lost, restart recommended
EXIT_CODE_CRASH = 99               # Unexpected crash, restart recommended


def maybe_sync_history(iteration: int, executor, trade_history_logger, ml_params: dict):
    """Run periodic trade history sync at a reduced interval."""
    if iteration % 30 != 0:
        return

    try:
        sync_result = executor.sync_trade_history_from_mt5(
            trade_history_logger,
            days_back=1,
            current_regime=ml_params.get('regime', 'NOT_SPECIFIED'),
            current_session=utils.get_current_session().get('name', 'NOT_SPECIFIED'),
        )
        if sync_result['added'] > 0:
            logger.info(f"[SYNC] History sync: {sync_result['added']} missing trades recovered from MT5")
    except Exception as e:
        logger.debug(f"History sync skipped: {e}")


def save_periodic_state(
    iteration: int,
    state_manager,
    last_grid_update,
    last_retrain_check,
    last_prediction_timestamp,
    last_predicted_atr,
    last_predicted_regime,
    ml_params,
    last_known_positions,
    strategy,
):
    """Persist key bot state on a fixed cadence."""
    if iteration % 20 != 0:
        return

    try:
        state_manager.set_iteration(iteration)

        if last_grid_update:
            state_manager.set_last_grid_update(last_grid_update)
        if last_retrain_check:
            state_manager.set_last_retrain_check(last_retrain_check)
        if last_prediction_timestamp:
            state_manager.set_last_prediction_timestamp(last_prediction_timestamp)

        state_manager.set_last_predicted_atr(last_predicted_atr)
        state_manager.set_last_predicted_regime(last_predicted_regime)
        state_manager.set_ml_params_cache(ml_params)
        state_manager.set_last_known_position_tickets(list(last_known_positions.keys()))

        strategy.save_state_periodic()
        logger.debug(f"[STATE SAVE] Iteration {iteration} state saved")
    except Exception as e:
        logger.warning(f"Periodic state save failed: {e}")

def auto_init_live_params():
    """
    Auto-detect live mode parameters from MT5
    
    Returns: dict with 'mode' and 'balance', or None if connection fails
    """
    try:
        executor = MT5Executor()
        if not executor.connect():
            logger.warning("Could not connect to MT5 for auto-init")
            return None
        
        account_info = executor.get_account_info()
        balance = account_info.get('balance', config.INITIAL_BALANCE)
        
        executor.disconnect()
        
        logger.info(f"Auto-detected MT5 balance: ${balance:,.2f}")
        
        return {
            'mode': 'live',
            'balance': balance
        }
    except Exception as e:
        logger.warning(f"Failed to auto-init live params: {e}")
        return None

def run_backtest_mode():
    """
    Run in BACKTEST mode
    
    Process:
    1. Load historical data
    2. Train ML model
    3. Run backtest simulation
    4. Generate performance report
    5. Save trade outcomes for learning
    """
    logger.info("="*60)
    logger.info("ADAPTIVE M1 GOLD GRID BOT - BACKTEST MODE")
    logger.info("="*60)
    
    # Initialize online learning engine (if enabled)
    online_engine = None
    if getattr(config, 'ONLINE_LEARNING_ENABLED', False):
        try:
            from online_learning_engine import OnlineLearningEngine
            online_engine = OnlineLearningEngine()
            online_engine.load_all_models()
            logger.info("Online Learning Engine loaded for backtest")
        except Exception as e:
            logger.error(f"Failed to load Online Learning Engine: {e}")
    
    # Initialize backtester and learning engine
    backtester = Backtester(initial_balance=config.INITIAL_BALANCE)
    learning_engine = LearningEngine()
    
    # Load historical data
    logger.info(f"Loading data from: {config.HISTORICAL_DATA_PATH}")
    if not backtester.load_historical_data():
        logger.error("Failed to load historical data")
        return False
    
    # Run backtest with auto-detected date range (pass None to use data min/max)
    metrics = backtester.run_backtest(
        start_date=None,  # Auto-detect from data
        end_date=None     # Auto-detect from data
    )
    
    if not metrics or 'error' in metrics:
        logger.error("Backtest failed")
        return False
    
    # Generate and display report
    report = backtester.generate_report()
    print(report)
    logger.info(report)
    
    # Save trade history
    if backtester.trades:
        import pandas as pd
        trades_df = pd.DataFrame(backtester.trades)
        trades_file = "logs/backtest_trades.csv"
        utils.ensure_directory_exists(trades_file)
        trades_df.to_csv(trades_file, index=False)
        logger.info(f"Trade history saved to: {trades_file}")
        
        # Log trade outcomes to learning engine
        logger.info("Logging trade outcomes for learning...")
        for trade in backtester.trades:
            learning_engine.log_trade_outcome({
                'timestamp': trade['exit_time'],
                'type': trade['type'],
                'entry_price': trade['entry_price'],
                'exit_price': trade['exit_price'],
                'profit_pips': trade['profit_pips'],
                'outcome': trade['outcome'],
                'hold_time_minutes': trade['hold_time_minutes'],
                'regime': trade['regime'],
                'grid_step_used': trade['grid_step_used'],
                'tp_used': trade['tp_used']
            })
            
            # Also record for online learning (if enabled)
            if online_engine:
                try:
                    # Build state dict (minimal for backtest - missing some real-time features)
                    state_dict = {
                        'regime': trade.get('regime', 'SIDEWAYS'),
                        'session': 'US',  # Default for backtest
                        'atr_percentile': 50,  # Would need historical context
                        'recent_pnl': 0,  # Simplified
                        'win_rate_30': 50,
                        'open_positions': 0,
                        'hour': trade['exit_time'].hour if hasattr(trade['exit_time'], 'hour') else 12
                    }
                    
                    # Build trade data for online learning
                    trade_data = {
                        'state': state_dict,
                        'params': {
                            'grid_step_pips': trade.get('grid_step_used', 0),
                            'tp_pips': trade.get('tp_used', 0)
                        },
                        'volatility': {
                            'predicted': 0,  # Not available in backtest
                            'actual': 0,
                            'components': [0]*5
                        },
                        'performance': {
                            'profit': trade['profit_pips'],
                            'sharpe': 0,  # Would need window calculation
                            'drawdown': 0
                        }
                    }
                    online_engine.record_trade(trade_data)
                except Exception as e:
                    logger.warning(f"Failed to record trade for online learning: {e}")
        
        logger.info(f"Logged {len(backtester.trades)} trades for learning")
        
        # Save online learning models (if enabled)
        if online_engine:
            online_engine.save_all_models()
            logger.info("Online learning models saved")
    
    # Save equity curve
    if backtester.equity_curve:
        import pandas as pd
        equity_df = pd.DataFrame(backtester.equity_curve)
        equity_file = "logs/backtest_equity.csv"
        equity_df.to_csv(equity_file, index=False)
        logger.info(f"Equity curve saved to: {equity_file}")
    
    logger.info("Backtest complete!")
    return True


def run_live_mode():
    """
    Run in LIVE mode
    
    Process:
    1. Connect to MT5
    2. Load or train ML model
    3. Initialize strategy
    4. Enter main trading loop
    5. Monitor positions and execute trades
    """
    logger.info("="*60)
    logger.info("ADAPTIVE M1 GOLD GRID BOT - LIVE MODE")
    logger.info("="*60)
    logger.warning("WARNING: This will trade with REAL MONEY!")
    
    # Initialize Online Learning Engine FIRST (if enabled)
    online_engine = None
    if getattr(config, 'ONLINE_LEARNING_ENABLED', False):
        try:
            from online_learning_engine import OnlineLearningEngine
            online_engine = OnlineLearningEngine()
            online_engine.load_all_models()
            logger.info("Online Learning Engine loaded successfully")
        except Exception as e:
            logger.error(f"Failed to load Online Learning Engine: {e}")
    
    # Initialize components (pass online_engine where needed)
    executor = MT5Executor()
    data_provider = DataProvider(mode=config.MODE_LIVE)
    risk_manager = RiskManager(initial_balance=config.INITIAL_BALANCE)
    ml_predictor = get_ml_predictor(online_learning_engine=online_engine)  # Factory: V1 or V2 based on config
    strategy = GridStrategy(risk_manager, ml_predictor)
    news_filter = NewsFilter()
    learning_engine = LearningEngine()
    basket_manager = BasketManager()
    
    # Initialize manual order protector
    manual_protector = ManualOrderProtector(executor)
    
    # Connect to MT5
    logger.info("Connecting to MT5...")
    if not executor.connect():
        logger.error("Failed to connect to MT5")
        return False
    
    # Auto-detect broker timezone
    logger.info("Detecting broker timezone...")
    tz_name, tz_offset = utils.detect_broker_timezone()
    logger.info(f"Broker timezone: {tz_name} (UTC{tz_offset:+d})")
    
    # Log current session
    current_session = utils.get_current_session()
    logger.info(f"Current trading session: {current_session['name']} - {current_session['description']}")
    
    # Clean up old pending orders on startup
    logger.info("Cleaning up old pending orders...")
    cancelled_count = executor.cancel_all_pending_orders(symbol=config.SYMBOL)
    if cancelled_count > 0:
        logger.info(f"Cleared {cancelled_count} old pending orders")
    
    # Sync trade history from MT5 (correct any discrepancies)
    logger.info("Syncing trade history from MT5...")
    try:
        trade_history_logger = get_trade_logger()
        sync_result = executor.sync_trade_history_from_mt5(
            trade_history_logger, 
            days_back=7,
            current_regime='NOT_SPECIFIED',
            current_session='NOT_SPECIFIED'
        )
        logger.info(f"Trade history sync: {sync_result['added']} new trades added from MT5")
    except Exception as e:
        logger.warning(f"Trade history sync failed: {e}")
    
    # Get account info
    account_info = executor.get_account_info()
    logger.info(f"Account Balance: ${account_info.get('balance', 0):,.2f}")
    logger.info(f"Account Equity:  ${account_info.get('equity', 0):,.2f}")
    
    # Update risk manager with actual balance
    actual_balance = account_info.get('balance', config.INITIAL_BALANCE)
    risk_manager.update_balance(actual_balance)
    
    # Check if model needs retraining (includes drift detection)
    if learning_engine.should_retrain(ml_predictor):
        logger.info("Auto-retrain triggered...")
        if learning_engine.auto_retrain_model(data_provider, ml_predictor):
            logger.info("Model retrained successfully")
            # Reset drift state after successful retrain
            ml_predictor.reset_drift_state()
        else:
            logger.warning("Model retrain failed, using existing model")
    
    # Load ML model or train
    if not ml_predictor.is_trained:
        logger.warning("ML model not trained. Run training first or bot will use default parameters.")
        # Optionally: Load recent data and train
        # data = data_provider.get_m1_data(count=20000)
        # ml_predictor.train_model(data)
    
    logger.info("Entering main trading loop...")
    logger.info("Press Ctrl+C to stop")
    
    # Initialize State Manager for persistent state
    state_manager = get_state_manager()
    
    # Initialize Cloud Reporter for real-time monitoring
    cloud = get_cloud_reporter()
    if cloud.enabled:
        logger.info("Cloud reporting enabled - Real-time monitoring active")
        # Start background worker thread for non-blocking sync
        cloud.start()
    else:
        logger.info("Cloud reporting disabled - Running in local mode only")
    last_cloud_sync = 0
    
    # Log Adaptive Parameters (data-driven from trade history)
    cached_adaptive_params = {}  # Cache for cloud sync
    try:
        from learning_engine import get_adaptive_engine
        adaptive_engine = get_adaptive_engine(online_learning_engine=online_engine)
        # Update balance for profit calculation (uses balance difference instead of trade history sum)
        adaptive_engine.update_balance(actual_balance, config.INITIAL_BALANCE)
        cached_adaptive_params = adaptive_engine.get_adaptive_config()
        logger.info("="*50)
        logger.info("ADAPTIVE PARAMETERS (Data-Driven)")
        logger.info("="*50)
        for key, value in cached_adaptive_params.items():
            logger.info(f"  {key}: {value}")
        logger.info("="*50)
    except Exception as e:
        logger.warning(f"Could not load adaptive parameters: {e}")
    
    # Initialize exit tracking variables BEFORE try block (must be accessible in except/finally and after)
    equity_stop_triggered = False
    exit_code = EXIT_CODE_SUCCESS
    
    try:
        # Restore iteration and timestamps from StateManager (survives restart)
        iteration = state_manager.get_iteration()
        last_grid_update = state_manager.get_last_grid_update()
        last_retrain_check = state_manager.get_last_retrain_check() or datetime.now()
        last_prediction_timestamp = state_manager.get_last_prediction_timestamp()
        last_predicted_atr = state_manager.get_last_predicted_atr()
        last_predicted_regime = state_manager.get_last_predicted_regime()
        
        logger.info(f"Restored from persistent state: iteration={iteration}")
        
        # Initialize ml_params from cache or defaults
        ml_params_cache = state_manager.get_ml_params_cache()
        ml_params = {
            'regime': ml_params_cache.get('regime', 'SIDEWAYS'),
            'predicted_atr': ml_params_cache.get('predicted_atr', 0),
            'grid_step_pips': ml_params_cache.get('grid_step_pips', config.BASE_GRID_STEP_PIPS),
            'tp_pips': ml_params_cache.get('tp_pips', config.BASE_TP_PIPS),
            'should_pause': ml_params_cache.get('should_pause', False),
            'use_trend_following': ml_params_cache.get('use_trend_following', False),
            'counter_trend_allowed': ml_params_cache.get('counter_trend_allowed', True),
            'max_positions': ml_params_cache.get('max_positions', 2)
        }
        mtf_data = None  # MTF data (M30) for trend confluence filter
        
        # Initialize trade history tracking
        trade_history_logger = get_trade_logger()
        # Initialize last_known_positions with currently open positions to avoid logging them as new closed positions on start
        last_known_positions = {p['ticket']: p for p in executor.get_positions(config.SYMBOL)}
        
        # Initialize MFE/MAE tracking for each position
        # Format: {ticket: {'mfe_pips': float, 'mae_pips': float}}
        position_extremes = {}
        for ticket, pos in last_known_positions.items():
            position_extremes[ticket] = {'mfe_pips': 0.0, 'mae_pips': 0.0}
        
        # Validate TF tickets against current open positions
        current_tickets = set(last_known_positions.keys())
        state_manager.validate_tf_tickets(current_tickets)
        
        logger.info(f"Initialized position tracking with {len(last_known_positions)} open positions")
        
        while True:
            iteration += 1
            current_time = datetime.now()
            
            # Log every iteration for debugging
            if iteration <= 3 or iteration % 10 == 0:
                logger.debug(f"[Iteration {iteration}] Starting...")
            
            # Check connection
            if not executor.check_connection():
                logger.error("Lost connection to MT5, attempting reconnect...")
                if not executor.connect():
                    logger.error("Reconnection failed")
                    break
            
            # Get current market data (M5 primary timeframe)
            m1_data = data_provider.get_m1_data(count=500)  # 500 M5 bars ≈ 42 hours
            
            if m1_data.empty:
                logger.warning("Failed to fetch M5 data, retrying...")
                time.sleep(5)
                continue
            
            # Calculate indicators for ML (required for predictions and tracking)
            m1_data = data_provider.calculate_all_indicators(m1_data)
            m1_data = data_provider.create_ml_features(m1_data)
            
            # Check again after indicator calculation
            if m1_data.empty or len(m1_data) == 0:
                logger.warning("Data became empty after indicator calculation, retrying...")
                time.sleep(5)
                continue
            
            # Get current price
            current_price = m1_data['close'].iloc[-1]
            
            # ========================================
            # PERIODIC RETRAIN CHECK (every 1 hour)
            # ========================================
            hours_since_retrain_check = (current_time - last_retrain_check).total_seconds() / 3600
            if hours_since_retrain_check >= 1.0:
                logger.debug("Checking if model needs retraining...")
                
                # Track actual result from previous prediction (for accuracy monitoring)
                if last_prediction_timestamp is not None:
                    atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
                    if atr_col in m1_data.columns:
                        actual_atr = m1_data[atr_col].iloc[-1]
                        actual_regime = ml_params.get('regime', 'SIDEWAYS')  # Current regime as actual
                        learning_engine.track_actual_result(
                            last_prediction_timestamp,
                            actual_atr,
                            actual_regime
                        )
                
                # Check if retrain needed (time-based, accuracy-based, or drift-based)
                if learning_engine.should_retrain(ml_predictor):
                    logger.info("[RETRAIN] PERIODIC RETRAIN: Starting model retrain...")
                    
                    # Run retrain (will use Pure Live Training if enough trades)
                    if learning_engine.auto_retrain_model(data_provider, ml_predictor):
                        logger.info("[SUCCESS] Model retrained successfully")
                        # Reload predictor with new model and reset drift state
                        ml_predictor = get_ml_predictor(online_learning_engine=online_engine)  # Factory: V1 or V2
                        ml_predictor.reset_drift_state()
                        strategy.ml_predictor = ml_predictor
                    else:
                        logger.warning("[WARNING] Model retrain failed, continuing with current model")
                
                last_retrain_check = current_time
            
            # ============================================================
            # CLOUD SYNC - Real-time monitoring (Even when market closed)
            # ============================================================
            if cloud.enabled and (time.time() - last_cloud_sync >= config.CLOUD_SYNC_INTERVAL_SECONDS):
                try:
                    # Get current account info
                    account_info = executor.get_account_info()
                    current_balance = account_info.get('balance', actual_balance)
                    current_equity = account_info.get('equity', current_balance)
                    
                    # Get current positions directly (don't rely on variable set later)
                    cloud_positions = executor.get_positions(config.SYMBOL)
                    
                    # Get daily trade summary
                    trade_logger = get_trade_logger()
                    summary = trade_logger.get_summary()
                    
                    # Calculate ACTUAL daily profit from today's closed trades
                    daily_profit = trade_logger.get_daily_pnl()
                    
                    # Determine status based on market state
                    market_open = utils.is_market_open(current_time)
                    bot_status = 'running' if market_open else 'idle'
                    
                    # Extract current filters from market data
                    current_filters = {}
                    if not m1_data.empty:
                        last_row = m1_data.iloc[-1]
                        fast_ema = getattr(config, 'FAST_EMA_PERIOD', 9)
                        med_ema = getattr(config, 'MEDIUM_EMA_PERIOD', 21)
                        current_filters = {
                            'rsi': round(float(last_row.get(f'rsi_{config.FEATURE_RSI_PERIOD}', 0)), 2),
                            'adx': round(float(last_row.get(f'adx_{config.FEATURE_ADX_PERIOD}', 0)), 2),
                            'atr': round(float(last_row.get(f'atr_{config.FEATURE_ATR_SHORT_PERIOD}', 0)), 4),
                            'bb_width': round(float(last_row.get(f'bb_width_{config.BB_PERIOD}', 0)), 4),
                            'bb_upper': round(float(last_row.get(f'bb_upper_{config.BB_PERIOD}', 0)), 2),
                            'bb_lower': round(float(last_row.get(f'bb_lower_{config.BB_PERIOD}', 0)), 2),
                            'bb_squeeze': bool(last_row.get('bb_squeeze', False)),
                            'z_score': round(float(last_row.get(f'zscore_{config.ZSCORE_PERIOD}', 0)), 2),
                            'ema_fast': round(float(last_row.get(f'ema_{fast_ema}', 0)), 2),
                            'ema_medium': round(float(last_row.get(f'ema_{med_ema}', 0)), 2),
                            'ema_200': round(float(last_row.get(f'ema_{config.FEATURE_EMA_PERIOD}', 0)), 2),
                            'ema_separation': round(float(last_row.get('ema_separation', 0)), 4),
                            'momentum': round(float(last_row.get(f'momentum_{getattr(config, "MOMENTUM_PERIOD", 5)}', 0)), 4),
                            'price': round(float(last_row.get('close', 0)), 2),
                        }
                    
                    # Refresh adaptive params for cloud sync (ensure fresh data)
                    try:
                        cached_adaptive_params = adaptive_engine.get_adaptive_config()
                    except Exception:
                        pass  # Keep stale cache if engine fails
                    
                    
                    # Create status payload with decision metrics
                    status = BotStatusPayload(
                        bot_id=cloud.bot_id,
                        status=bot_status,
                        balance=current_balance,
                        equity=current_equity,
                        profit=daily_profit,
                        open_positions_count=len(cloud_positions),
                        daily_trades=summary.get('total_trades', 0),
                        daily_profit=daily_profit,
                        regime=ml_params.get('regime', 'SIDEWAYS'),
                        trend_direction=state_manager.get_current_trend_direction(),
                        current_session=utils.get_current_session().get('name', 'UNKNOWN'),
                        last_price=current_price,
                        iteration=iteration,
                        # Decision metrics
                        ml_params=ml_params,
                        adaptive_params=cached_adaptive_params,
                        filters=current_filters
                    )
                    
                    # Sync status and positions
                    cloud.sync_status(status)
                    cloud.sync_positions(cloud_positions)
                    
                    # Retry pending operations from queue
                    if cloud.pending_queue:
                        cloud.retry_pending_operations()
                    
                    last_cloud_sync = time.time()
                    logger.info(f"Cloud sync OK: balance={current_balance:.2f}, positions={len(cloud_positions)}")
                    
                except Exception as e:
                    logger.warning(f"Cloud sync error: {e}")
            
            # Check news filter - only block NEW orders, still manage existing positions
            news_paused = news_filter.should_pause_grid(current_time)
            if news_paused:
                logger.info("News event active: new orders paused, existing positions still managed")
            
            # Check if market is open
            if not utils.is_market_open(current_time):
                logger.info("Market is closed")
                time.sleep(300)  # Wait 5 minutes
                continue
            
            # Check trading session
            if not utils.is_trading_session(current_time):
                logger.info("Outside trading session, waiting...")
                time.sleep(60)
                continue
            
            # ============================================================
            # FAST REGIME CHECK (every 30 seconds) — lightweight
            # Only checks fast indicators for critical regime changes
            # (STRONG_TREND, PENDING_BREAKOUT) -> triggers immediate full update
            # ============================================================
            fast_regime_interval = getattr(config, 'FAST_REGIME_CHECK_ITERATIONS', 6)
            if getattr(config, 'FAST_REGIME_CHECK_ENABLED', True) and iteration % fast_regime_interval == 0:
                try:
                    fast_regime = strategy.ml_predictor.check_fast_regime(m1_data)
                    if fast_regime is not None and fast_regime != ml_params.get('regime'):
                        logger.warning(
                            f"[FAST REGIME] Critical regime detected: {fast_regime} "
                            f"(was {ml_params.get('regime')}), triggering immediate ML update"
                        )
                        # Force immediate full update by resetting last_grid_update
                        last_grid_update = None
                except Exception as e:
                    logger.debug(f"Fast regime check error: {e}")
            
            # Update ML parameters every 3 minutes (was 10 minutes)
            ml_update_seconds = getattr(config, 'ML_PARAMS_UPDATE_SECONDS', 180)
            if last_grid_update is None or (current_time - last_grid_update).total_seconds() >= ml_update_seconds:
                logger.info("Updating grid parameters from ML...")
                ml_params = strategy.update_grid_params_from_ml(m1_data)
                
                # Track prediction for accuracy monitoring
                learning_engine.track_prediction(
                    timestamp=current_time,
                    predicted_atr=ml_params['predicted_atr'],
                    predicted_regime=ml_params['regime'],
                    current_data=m1_data
                )
                
                # Store for later actual result comparison
                last_prediction_timestamp = current_time
                last_predicted_atr = ml_params['predicted_atr']
                last_predicted_regime = ml_params['regime']
                
                # Get adaptive parameters from trade feedback
                adaptive_params = learning_engine.get_adaptive_parameters()
                # Update cached_adaptive_params from FULL adaptive engine (includes _performance, all params)
                try:
                    cached_adaptive_params = adaptive_engine.get_adaptive_config()
                except Exception:
                    cached_adaptive_params = adaptive_params
                
                # Apply adaptive multipliers to grid parameters
                ml_params['grid_step_pips'] *= adaptive_params['grid_step_multiplier']
                ml_params['tp_pips'] *= adaptive_params['tp_multiplier']
                
                # Wire risk_multiplier into ml_params for lot sizing
                ml_params['risk_multiplier'] = adaptive_params.get('risk_multiplier', 1.0)
                
                # Update strategy with adaptive parameters
                strategy.current_grid_step = ml_params['grid_step_pips']
                strategy.current_tp = ml_params['tp_pips']
                
                # Fetch MTF data (M30) for confluence filter
                try:
                    mtf_data_new = data_provider.get_mtf_data(count=100)  # 100 bars for EMA25 on M30
                    if mtf_data_new is not None and not mtf_data_new.empty:
                        mtf_data = data_provider.calculate_ema(mtf_data_new, config.MTF_EMA_PERIOD)
                        mtf_trend = strategy.get_mtf_trend_direction(mtf_data)
                        logger.info(f"{config.MTF_TIMEFRAME} Trend: {mtf_trend} (EMA{config.MTF_EMA_PERIOD})")
                    else:
                        logger.warning(f"{config.MTF_TIMEFRAME} data fetch returned empty, MTF filter will be skipped")
                        mtf_data = None
                except Exception as e:
                    logger.warning(f"Failed to get {config.MTF_TIMEFRAME} data: {e}. MTF filter will be skipped.")
                    mtf_data = None
                
                # Log current session info
                session = utils.get_current_session()
                logger.info(f"Session: {session['name']} (Gridx{session['grid_step_multiplier']}, TPx{session['tp_multiplier']})")
                
                # Recalculate grid levels EVERY TIME ML params are updated (every 10 minutes)
                # This is critical - without recalculation, grid_levels will be empty and no signals generated
                strategy.calculate_grid_levels(current_price, ml_params, num_levels=3, market_data=m1_data)
                last_grid_update = current_time
                logger.info(f"[Iter {iteration}] Grid update complete, proceeding to main loop...")
                
                # ====== DRIFT KILL SWITCH CHECK ======
                should_halt, halt_reason = ml_predictor.should_halt_trading()
                if should_halt:
                    # Check if we're in cooldown period
                    pause_until = state_manager.get_drift_pause_until()
                    if pause_until and datetime.now() < pause_until:
                        remaining_mins = (pause_until - datetime.now()).total_seconds() / 60
                        logger.warning(f"DRIFT HALT: Still paused until {pause_until.strftime('%H:%M:%S')} ({remaining_mins:.0f} mins remaining)")
                        time.sleep(60)
                        continue
                    
                    logger.critical(f"DRIFT KILL SWITCH ACTIVATED: {halt_reason}")
                    logger.critical("Halting new position opening. Existing positions will be managed.")
                    
                    # Set pause timestamp
                    from datetime import timedelta
                    pause_duration = getattr(config, 'DRIFT_AUTO_PAUSE_MINUTES', 30)
                    pause_until = datetime.now() + timedelta(minutes=pause_duration)
                    state_manager.set_drift_pause_until(pause_until)
                    state_manager.save_state()
                    
                    # Continue loop but skip signal generation
                    ml_params['should_pause'] = True
                    logger.warning(f"Trading paused until {pause_until.strftime('%H:%M:%S')} (auto-resume in {pause_duration} mins)")
            
            # Get current account info (already fetched in cloud sync above)
            account_info = executor.get_account_info()
            current_balance = account_info.get('balance', actual_balance)
            current_equity = account_info.get('equity', current_balance)
            
            # Update risk manager and adaptive engine with current balance
            risk_manager.update_balance(current_balance)
            try:
                adaptive_engine.update_balance(current_balance)
            except:
                pass  # adaptive_engine may not be defined if init failed
            
            # Check equity stop
            if risk_manager.check_equity_stop(current_equity):
                logger.critical("EQUITY STOP TRIGGERED - SHUTTING DOWN")
                
                # CRITICAL: Close ALL open positions before shutdown
                logger.critical("EMERGENCY CLOSE: Closing all open positions...")
                mt5_positions = executor.get_positions(config.SYMBOL)
                closed_count = 0
                failed_count = 0
                
                for pos in mt5_positions:
                    ticket = pos.get('ticket')
                    if ticket:
                        if executor.close_position(ticket):
                            logger.info(f"  Emergency closed position #{ticket}")
                            closed_count += 1
                        else:
                            logger.error(f"  FAILED to close position #{ticket}")
                            failed_count += 1
                
                # Also cancel all pending orders
                mt5_pending = executor.get_orders(config.SYMBOL)
                cancelled_count = 0
                for order in mt5_pending:
                    ticket = order.get('ticket')
                    if ticket:
                        if executor.cancel_order(ticket):
                            cancelled_count += 1
                
                logger.critical(
                    f"EMERGENCY CLOSE COMPLETE: {closed_count} positions closed, "
                    f"{failed_count} failed, {cancelled_count} pending orders cancelled"
                )
                
                if failed_count > 0:
                    logger.critical(f"WARNING: {failed_count} positions could not be closed! Manual intervention required!")
                
                # Set flag for exit code handling - DO NOT RESTART after equity stop
                equity_stop_triggered = True
                logger.critical("EXIT CODE: EQUITY_STOP - Bot will NOT auto-restart")
                break
            
            # Sync open positions from MT5
            mt5_positions = executor.get_positions(config.SYMBOL)
            
            # Update MFE/MAE for all open positions
            for pos in mt5_positions:
                ticket = pos.get('ticket')
                if ticket and ticket != 0:
                    entry_price = pos.get('price_open', 0)
                    order_type = pos.get('type', 0)  # 0=BUY, 1=SELL
                    
                    # Calculate current profit/loss in pips
                    if order_type == 0:  # BUY
                        current_pips = (current_price - entry_price) * 100
                    else:  # SELL
                        current_pips = (entry_price - current_price) * 100
                    
                    # Initialize tracking for new positions
                    if ticket not in position_extremes:
                        position_extremes[ticket] = {'mfe_pips': 0.0, 'mae_pips': 0.0}
                    
                    # Update MFE (Maximum Favorable Excursion) - track best profit
                    if current_pips > position_extremes[ticket]['mfe_pips']:
                        position_extremes[ticket]['mfe_pips'] = current_pips
                    
                    # Update MAE (Maximum Adverse Excursion) - track worst loss
                    if current_pips < position_extremes[ticket]['mae_pips']:
                        position_extremes[ticket]['mae_pips'] = current_pips
            
            # Retry adding SL/TP to unprotected positions (Error 10016 handling)
            executor.retry_unprotected_positions()
            
            # DETECT CLOSED POSITIONS - Get directly from MT5 history for accuracy
            current_tickets = {p['ticket'] for p in mt5_positions}
            closed_tickets = [t for t in last_known_positions if t not in current_tickets]
            
            for ticket in closed_tickets:
                # GHOST ORDER FIX: Skip ticket 0 (invalid - from previous crash)
                if ticket == 0:
                    logger.warning("Skipping Ticket 0 (ghost order from previous crash)")
                    continue
                
                pos_info = last_known_positions[ticket]
                
                # Get ACCURATE trade info directly from MT5 history
                history_deals = executor.get_deals_by_ticket(ticket, days_back=1)
                
                if history_deals:
                    # Sum ALL exit deals (position may have multiple partial closes)
                    exit_deals = [d for d in history_deals if d.get('entry') == 1]  # DEAL_ENTRY_OUT
                    
                    if exit_deals:
                        # Sum profit from ALL exit deals for this position
                        real_profit = sum(
                            d.get('profit', 0) + d.get('commission', 0) + d.get('swap', 0)
                            for d in exit_deals
                        )
                        # Use last exit deal price as the exit price
                        exit_price = exit_deals[-1].get('price', current_price)
                        # CRITICAL: Use position's price_open (averaged by MT5) as entry
                        # Do NOT use entry_deal.price — it's only ONE of potentially many entries
                        entry_price = pos_info.get('price_open', 0)
                        
                        # SANITY CHECK: profit direction must match price movement
                        volume = pos_info.get('volume', 0)
                        order_type = pos_info.get('type', 0)
                        if order_type == 0:  # BUY
                            expected_direction = 1 if exit_price > entry_price else -1
                        else:  # SELL
                            expected_direction = 1 if entry_price > exit_price else -1
                        actual_direction = 1 if real_profit > 0 else -1
                        
                        if entry_price > 0 and abs(real_profit) > 0.5 and expected_direction != actual_direction:
                            # MT5 deal profit disagrees with price movement — recalculate
                            if order_type == 0:
                                price_diff = exit_price - entry_price
                            else:
                                price_diff = entry_price - exit_price
                            recalculated = price_diff * 100 * volume
                            logger.warning(
                                f"[!] PROFIT MISMATCH for #{ticket}: MT5 says ${real_profit:.2f} but "
                                f"prices say ${recalculated:.2f} (Entry={entry_price:.2f} Exit={exit_price:.2f}). "
                                f"Using recalculated value."
                            )
                            real_profit = recalculated
                    else:
                        # No exit deals found — sum all deals
                        real_profit = sum(d.get('profit', 0) + d.get('commission', 0) + d.get('swap', 0) for d in history_deals)
                        exit_price = history_deals[-1].get('price', current_price)
                        entry_price = pos_info.get('price_open', 0)
                else:
                    # No history found - CALCULATE profit from price difference
                    # DO NOT use pos_info.get('profit') - it's floating profit, not realized!
                    entry_price = pos_info.get('price_open', 0)
                    exit_price = current_price  # Fallback to current price
                    volume = pos_info.get('volume', 0)
                    order_type = pos_info.get('type', 0)  # 0=BUY, 1=SELL
                    
                    # Calculate profit manually from price difference
                    if order_type == 0:  # BUY
                        price_diff = exit_price - entry_price
                    else:  # SELL
                        price_diff = entry_price - exit_price
                    
                    # For XAUUSD: 1 pip = 0.01, profit = pips * pip_value * volume
                    # Pip value for XAUUSD = 1 (1 pip = $1 per 0.01 lot)
                    profit_pips = price_diff * 100
                    real_profit = profit_pips * volume
                    
                    logger.warning(
                        f"[!] FALLBACK CALCULATION for ticket {ticket}: "
                        f"No MT5 history found. Calculated profit from prices: "
                        f"Entry={entry_price:.2f}, Exit={exit_price:.2f}, "
                        f"Volume={volume}, Profit=${real_profit:.2f}"
                    )
                
                # Calculate profit in pips accurately
                trade_type = pos_info.get('type_name') or ('BUY' if pos_info.get('type') == 0 else 'SELL')
                if trade_type == 'BUY':
                    profit_pips = (exit_price - entry_price) * 100
                else:
                    profit_pips = (entry_price - exit_price) * 100
                
                # Get MFE/MAE for this position (if tracked)
                extremes = position_extremes.get(ticket, {'mfe_pips': None, 'mae_pips': None})
                mfe_pips = extremes['mfe_pips']
                mae_pips = extremes['mae_pips']
                
                # CRITICAL: Always get current regime and session (never use UNKNOWN)
                # Prioritize: 1) ml_params, 2) strategy state, 3) direct calculation
                current_regime = (
                    ml_params.get('regime') if ml_params else None
                ) or strategy.current_regime or 'SIDEWAYS'  # Default to SIDEWAYS, never UNKNOWN
                
                current_session_info = utils.get_current_session()
                current_session = current_session_info.get('name', 'ASIA')  # Default to ASIA, never UNKNOWN
                
                # Log the closed trade with accurate data including MFE, MAE, and price_after_close
                log_closed_position(
                    pos_info, 
                    real_profit, 
                    exit_price,
                    regime=current_regime,
                    session=current_session,
                    mfe_pips=mfe_pips,
                    mae_pips=mae_pips,
                    price_after_close=current_price
                )
                
                # Clean up tracking for closed position
                if ticket in position_extremes:
                    del position_extremes[ticket]
                
                # Also provide feedback to learning engine if it's a bot trade
                if 'GRID' in pos_info.get('comment', '') or 'TF' in pos_info.get('comment', ''):
                    # Use strategy's actual grid step (non-zero even in TF mode)
                    actual_grid_step = strategy.current_grid_step if strategy.current_grid_step > 0 else ml_params.get('grid_step_pips', config.BASE_GRID_STEP_PIPS)
                    learning_engine.log_trade_outcome({
                        'timestamp': datetime.now(),
                        'type': trade_type,
                        'entry_price': entry_price,
                        'exit_price': exit_price,
                        'profit_pips': profit_pips,
                        'outcome': 'WIN' if real_profit > 0 else 'LOSS',
                        'regime': ml_params.get('regime', 'SIDEWAYS'),
                        'grid_step_used': actual_grid_step,
                        'tp_used': ml_params.get('tp_pips', 0)
                    })
                    
                    # Also record for online learning (if enabled)
                    if online_engine:
                        try:
                            # Get trade summary from TradeHistoryLogger (existing singleton)
                            trade_logger = get_trade_logger()
                            summary = trade_logger.get_summary()
                            
                            # Get current market data for volatility (reuse m1_data from outer scope)
                            # m1_data already exists from line 383 in the main loop
                            atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
                            current_atr = float(m1_data[atr_col].iloc[-1]) if atr_col in m1_data.columns else 0
                            
                            # Get volatility component predictions from VolatilityEnsemble
                            # Extension 4: Use real component values instead of current_atr/5
                            vol_components = ml_params.get('volatility_components')
                            if not vol_components or all(c == 0 for c in vol_components):
                                # Fallback: compute real components from ensemble
                                try:
                                    from ml_regime import get_volatility_ensemble
                                    _ve = get_volatility_ensemble()
                                    _measures = _ve.get_all_volatility_measures(m1_data)
                                    vol_components = [
                                        float(_measures.get('atr_short', 0) or 0),
                                        float(_measures.get('atr_long', 0) or 0),
                                        float(_measures.get('std', 0) or 0),
                                        float(_measures.get('parkinson', 0) or 0),
                                        float(_measures.get('garman_klass', 0) or 0),
                                    ]
                                except Exception:
                                    vol_components = [current_atr] * 5
                            
                            # Safe value extraction (guard against NaN)
                            import math
                            def safe_val(val, default=0):
                                """Return default if val is None, NaN, or Inf"""
                                if val is None:
                                    return default
                                try:
                                    if math.isnan(float(val)) or math.isinf(float(val)):
                                        return default
                                except (ValueError, TypeError):
                                    return default
                                return float(val)
                            
                            rsi_val = safe_val(m1_data['rsi'].iloc[-1] if 'rsi' in m1_data.columns else None, 50)
                            adx_val = safe_val(m1_data['adx'].iloc[-1] if 'adx' in m1_data.columns else None, 25)
                            spread_val = safe_val(m1_data['spread'].iloc[-1] if 'spread' in m1_data.columns else None, 1.0)
                            
                            # Build state dict from available data
                            vol_ratio = safe_val(ml_params.get('volatility_ratio', 1.0), 1.0)
                            account_info = executor.get_account_info()
                            balance = account_info.get('balance', config.INITIAL_BALANCE) if account_info else config.INITIAL_BALANCE
                            
                            state_dict = {
                                'regime': ml_params.get('regime', 'SIDEWAYS'),
                                'session': utils.get_current_session().get('name', 'US'),
                                'atr_percentile': min(100, vol_ratio * 50),  # Capped at 100
                                'rsi': rsi_val,
                                'adx': adx_val,
                                'hurst': safe_val(ml_params.get('hurst_exponent', 0.5), 0.5),
                                'ema_separation': safe_val(ml_params.get('ema_separation', 0), 0),
                                'recent_pnl': safe_val(summary.get('total_profit_usd', 0), 0),
                                'balance_pct': (balance / config.INITIAL_BALANCE - 1) * 100,
                                'win_rate_30': safe_val(summary.get('win_rate', 50), 50),
                                'drawdown': 0,  # Simplified - no per-trade drawdown tracking
                                'open_positions': len(strategy.open_positions),
                                'grid_profit_10': safe_val(summary.get('grid_trades', {}).get('total_profit', 0), 0),
                                'tf_profit_10': safe_val(summary.get('tf_trades', {}).get('total_profit', 0), 0),
                                'consecutive_losses': trade_logger.get_consecutive_losses(),
                                'hour': datetime.now().hour,
                                'volatility_rank': min(100, vol_ratio * 50),
                                'spread': spread_val,
                                'equity_high_distance': 0,
                                'trades_today': summary.get('total_trades', 0)
                            }
                            
                            # Build trade data for online learning
                            trade_data = {
                                'state': state_dict,
                                'params': {
                                    'grid_step_pips': ml_params.get('grid_step_pips', 0),
                                    'tp_pips': ml_params.get('tp_pips', 0),
                                    'max_positions': ml_params.get('max_grid_positions', config.MAX_GRID_POSITIONS),
                                    'grid_enabled': ml_params.get('grid_enabled', True),
                                    'tf_enabled': ml_params.get('tf_enabled', True),
                                    'risk_per_trade': ml_params.get('risk_per_trade', getattr(config, 'RISK_PER_TRADE', config.BASE_RISK_PERCENT))
                                },
                                'volatility': {
                                    'predicted': safe_val(ml_params.get('predicted_atr', current_atr), current_atr),
                                    'actual': safe_val(current_atr, 0),
                                    'components': [safe_val(c, 0) for c in vol_components]
                                },
                                'performance': {
                                    'profit': profit_pips,
                                    'sharpe': 0,  # Per-trade sharpe not meaningful
                                    'drawdown': 0
                                }
                            }
                            online_engine.record_trade(trade_data)
                            
                            # Periodic model save (every N trades, but not on trade 0)
                            total_trades = summary.get('total_trades', 0)
                            if total_trades > 0 and total_trades % config.ONLINE_MODEL_SAVE_FREQUENCY == 0:
                                online_engine.save_all_models()
                                logger.info(f"[ONLINE LEARNING] Models saved after {total_trades} trades")
                                
                        except Exception as e:
                            logger.warning(f"Failed to record trade for online learning: {e}")
                    
                    logger.info(
                        f"Trade closed [MT5 VERIFIED]: #{ticket} {trade_type} | "
                        f"Entry: {entry_price:.2f}, Exit: {exit_price:.2f} | "
                        f"P/L: ${real_profit:.2f} ({profit_pips:.1f} pips)"
                    )

            # Update last known positions for next iteration
            last_known_positions = {p['ticket']: p for p in mt5_positions}
            
            strategy.open_positions = mt5_positions
            strategy.sync_trend_follow_tickets()  # Clean up stale TF tickets
            
            # Sync pending orders from MT5 (CRITICAL: must sync before generating signals)
            mt5_pending = executor.get_orders(config.SYMBOL)
            strategy.pending_orders = mt5_pending
            
            # Cancel stale pending orders (every 2 minutes for M1 fast response)
            if iteration % 24 == 0:  # 24 iterations * 5 sec = 2 minutes
                # ADAPTIVE max_distance_pips based on volatility
                # High volatility = wider acceptable range to avoid excessive cancellations
                volatility_ratio = ml_params.get('volatility_ratio', 1.0)
                adaptive_max_distance = int(100 * max(1.0, volatility_ratio))  # 100-200+ pips
                adaptive_max_distance = min(adaptive_max_distance, 300)  # Cap at 300 pips
                
                cancelled = strategy.cancel_stale_pending_orders(
                    current_price,
                    max_age_hours=2,       # 2 hour timeout (increased from 1)
                    max_distance_pips=adaptive_max_distance  # Adaptive based on volatility
                )
                
                # Delete cancelled orders from MT5
                for order in cancelled:
                    if order.get('ticket'):
                        executor.cancel_order(order['ticket'])
            
            # Check breakeven and trailing stops
            positions_to_modify = strategy.check_breakeven(mt5_positions, current_price)
            positions_to_modify += strategy.apply_trailing_stop(mt5_positions, current_price, m1_data)
            
            # DEDUP: If both breakeven AND trailing triggered for same ticket,
            # keep the BEST SL (highest for BUY, lowest for SELL)
            seen_tickets = {}
            for pos in positions_to_modify:
                ticket = pos.get('ticket')
                if ticket is None:
                    continue
                if ticket not in seen_tickets:
                    seen_tickets[ticket] = pos
                else:
                    # Same ticket appeared twice — keep the better SL
                    existing = seen_tickets[ticket]
                    order_type = pos.get('type_name') or ('BUY' if pos.get('type') == 0 else 'SELL')
                    if order_type == 'BUY':
                        # BUY: higher SL is better (more locked-in profit)
                        if pos['sl'] > existing['sl']:
                            seen_tickets[ticket] = pos
                    else:
                        # SELL: lower SL is better
                        if pos['sl'] < existing['sl'] or existing['sl'] == 0:
                            seen_tickets[ticket] = pos
                    logger.debug(f"Dedup SL modify for #{ticket}: kept {seen_tickets[ticket]['sl']:.2f}")
            positions_to_modify = list(seen_tickets.values())
            
            # Apply trailing TP for Trend Following positions
            tp_to_modify = strategy.apply_trailing_tp(mt5_positions, current_price)
            
            # Modify positions in MT5 (SL changes) - with return value check
            sl_modified_count = 0
            sl_failed_count = 0
            for pos in positions_to_modify:
                if executor.modify_order(pos['ticket'], new_sl=pos['sl']):
                    sl_modified_count += 1
                else:
                    sl_failed_count += 1
                    logger.warning(f"Failed to update SL for ticket {pos['ticket']}")
            
            if sl_modified_count > 0:
                logger.info(f"Updated SL for {sl_modified_count} positions")
            if sl_failed_count > 0:
                logger.warning(f"Failed to update SL for {sl_failed_count} positions")
            
            # Modify positions in MT5 (TP changes for trailing TP) - with return value check
            tp_modified_count = 0
            tp_failed_count = 0
            for pos in tp_to_modify:
                if executor.modify_order(pos['ticket'], new_tp=pos['tp']):
                    tp_modified_count += 1
                else:
                    tp_failed_count += 1
                    logger.warning(f"Failed to update TP for ticket {pos['ticket']}")
            
            if tp_modified_count > 0:
                logger.info(f"Updated trailing TP for {tp_modified_count} positions")
            if tp_failed_count > 0:
                logger.warning(f"Failed to update TP for {tp_failed_count} positions")
            
            # ============================================================
            # MANUAL ORDER PROTECTION
            # Protect manual orders placed from MT5 terminal
            # ============================================================
            try:
                manual_protector.protect_positions(current_price)
            except Exception as e:
                logger.error(f"Manual order protection error: {e}")
            
            # ============================================================
            # TF FLOATING LOSS PROTECTION
            # Close any TF position with floating loss > TF_MAX_FLOATING_LOSS_PERCENT of balance
            # ============================================================
            tf_max_loss_usd = current_balance * (config.TF_MAX_FLOATING_LOSS_PERCENT / 100.0)
            tf_loss_closed_count = 0
            
            for pos in mt5_positions:
                comment = pos.get('comment', '')
                # Check if this is a TF position
                if 'TF_BUY' in comment or 'TF_SEL' in comment:
                    floating_profit = pos.get('profit', 0)
                    ticket = pos.get('ticket')
                    
                    # Check if floating loss exceeds threshold
                    if floating_profit < -tf_max_loss_usd:
                        loss_pct = abs(floating_profit) / current_balance * 100
                        logger.warning(
                            f"TF MAX LOSS TRIGGERED: Position #{ticket} has floating loss "
                            f"${floating_profit:.2f} ({loss_pct:.2f}% of balance) > {config.TF_MAX_FLOATING_LOSS_PERCENT}% limit"
                        )
                        
                        # Close this position immediately
                        if executor.close_position(ticket):
                            logger.info(f"  TF MAX LOSS: Closed position #{ticket} at loss ${floating_profit:.2f}")
                            tf_loss_closed_count += 1
                            # Remove from TF tickets tracking
                            strategy.trend_follow_tickets.discard(ticket)
                        else:
                            logger.error(f"  TF MAX LOSS: FAILED to close position #{ticket}!")
            
            if tf_loss_closed_count > 0:
                logger.warning(f"TF MAX LOSS PROTECTION: Closed {tf_loss_closed_count} TF positions exceeding {config.TF_MAX_FLOATING_LOSS_PERCENT}% loss limit")
                # Save state immediately to preserve TF ticket changes (crash protection)
                state_manager.set_trend_follow_tickets(strategy.trend_follow_tickets)
                state_manager.increment_tf_consecutive_losses()
                
                # Check if we should pause TF trading due to consecutive losses
                consecutive_losses = state_manager.get_tf_consecutive_losses()
                if consecutive_losses >= config.TF_MAX_CONSECUTIVE_LOSSES:
                    from datetime import timedelta
                    pause_until = datetime.now() + timedelta(minutes=config.TF_PAUSE_MINUTES)
                    state_manager.set_tf_pause_until(pause_until)
                    logger.warning(f"TF PAUSED: {consecutive_losses} consecutive losses, pausing until {pause_until}")
                
                state_manager.save_state()
                logger.debug(f"[STATE] Saved after TF max loss close, consecutive losses: {consecutive_losses}")
            
            # REGIME/TREND CHANGE EXIT - Close TF positions when regime changes or trend reverses
            # ml_params is now always defined (initialized before loop)
            current_regime = ml_params.get('regime', 'SIDEWAYS')
            current_trend_direction = ml_params.get('trend_direction', None)
            
            tf_positions_to_close = strategy.check_trend_follow_exit(
                mt5_positions, current_price, current_regime, current_trend_direction
            )
            
            closed_count = 0
            for ticket in tf_positions_to_close:
                if executor.close_position(ticket):
                    logger.info(f"  EXIT: Closed TF position #{ticket}")
                    closed_count += 1
                else:
                    logger.error(f"  EXIT: Failed to close TF position #{ticket}")
            
            if tf_positions_to_close:
                logger.info(f"TF EXIT: Closed {closed_count}/{len(tf_positions_to_close)} TF positions")
                # Save state immediately after TF exits (crash protection)
                state_manager.set_trend_follow_tickets(strategy.trend_follow_tickets)
                state_manager.save_state()
                logger.debug(f"[STATE] Saved after TF regime/trend exit")
            
            # BASKET PROFIT CLOSING - Check every iteration
            if config.BASKET_PROFIT_ENABLED and len(mt5_positions) >= config.BASKET_MIN_POSITIONS:
                basket_signal = basket_manager.check_basket_close_signal(
                    mt5_positions, current_price, current_balance
                )
                if basket_signal:
                    logger.info(f"BASKET CLOSE: Closing {len(basket_signal['tickets_to_close'])} {basket_signal['basket_type']} positions")
                    logger.info(f"  Total profit: {basket_signal['total_profit_pips']:.1f} pips, ${basket_signal['total_profit_usd']:.2f}")
                    
                    # Close all positions in basket with error tracking
                    basket_closed = 0
                    basket_failed = 0
                    for ticket in basket_signal['tickets_to_close']:
                        if executor.close_position(ticket):
                            logger.info(f"  Closed position #{ticket}")
                            basket_closed += 1
                        else:
                            logger.error(f"  Failed to close position #{ticket}")
                            basket_failed += 1
                    
                    logger.info(f"BASKET CLOSE SUMMARY: {basket_closed}/{len(basket_signal['tickets_to_close'])} closed successfully")
                    if basket_failed > 0:
                        logger.warning(f"  {basket_failed} positions failed to close - will retry next iteration")
            
            # Update trailing pending orders
            strategy.update_pending_orders(current_price)
            
            # ============================================================
            # NEAR FILL MECHANISM - Convert pending orders to market orders
            # when price gets close (within NEAR_FILL_THRESHOLD_PIPS)
            # ============================================================
            if config.NEAR_FILL_ENABLED and iteration % config.NEAR_FILL_CHECK_INTERVAL == 0:
                near_fill_orders = strategy.check_near_fill_orders(current_price)
                
                for nf_order in near_fill_orders:
                    # First, cancel the pending order
                    if executor.cancel_order(nf_order['ticket']):
                        logger.info(
                            f"NEAR FILL: Cancelled pending #{nf_order['ticket']} "
                            f"({nf_order['original_action']} @ {nf_order['order_price']:.2f})"
                        )
                        
                        # Then, execute as market order
                        result = executor.place_market_order(
                            symbol=config.SYMBOL,
                            volume=nf_order['volume'],
                            order_type=nf_order['action'],
                            sl=nf_order['sl'],
                            tp=nf_order['tp'],
                            comment=nf_order['comment']
                        )
                        
                        if result:
                            logger.info(
                                f"NEAR FILL: Market {nf_order['action']} executed @ {current_price:.2f} "
                                f"(was pending @ {nf_order['order_price']:.2f}, saved {nf_order['distance_pips']:.1f} pips)"
                            )
                        else:
                            logger.error(f"NEAR FILL: Failed to execute market order for cancelled pending #{nf_order['ticket']}")
                    else:
                        logger.warning(f"NEAR FILL: Failed to cancel pending #{nf_order['ticket']}, skipping market execution")
            
            # Generate entry signals (every 5 minutes for M5 candle alignment)
            # Skip new order creation if news filter is active
            if news_paused:
                if iteration % 60 == 0:
                    logger.info(f"[Iter {iteration}] Skipping entry signals - news event active")
            elif iteration % 60 == 0:  # Every ~5 minutes (5 sec sleep * 60)
                logger.info(f"[Iter {iteration}] Checking entry signals...")
                
                # Pass market_data, ml_params, and mtf_data for filters
                # mtf_data is now always defined (initialized before loop)
                signals = strategy.get_entry_signals(
                    current_price, 
                    current_balance,
                    market_data=m1_data,    # For RSI/Z-Score filters
                    ml_params=ml_params,    # For pause/trend logic
                    m30_data=mtf_data       # For MTF confluence (can be None)
                )
                
                logger.info(f"[Iter {iteration}] Generated {len(signals)} signals")
                
                # Execute signals
                for signal in signals:
                    # Check position limits
                    if not risk_manager.can_open_new_position(len(strategy.open_positions)):
                        logger.warning("Max positions reached, skipping signal")
                        continue
                    
                    # SPREAD FILTER: Skip entry if spread is too wide (ATR-adaptive)
                    if getattr(config, 'MAX_SPREAD_FILTER_ENABLED', True):
                        try:
                            import MetaTrader5 as _mt5
                            _tick = _mt5.symbol_info_tick(config.SYMBOL)
                            if _tick:
                                current_spread_pips = abs(_tick.ask - _tick.bid) * 100  # Convert to pips
                                # ATR-adaptive spread limit: scales with volatility
                                atr_spread_mult = getattr(config, 'MAX_SPREAD_ATR_MULT', 0.05)
                                current_atr_pips = strategy.current_atr_pips if hasattr(strategy, 'current_atr_pips') and strategy.current_atr_pips else 0
                                if current_atr_pips > 0:
                                    max_spread = current_atr_pips * atr_spread_mult
                                else:
                                    max_spread = getattr(config, 'MAX_SPREAD_PIPS', 25)
                                max_spread = max(max_spread, 5)  # Never less than 5 pips
                                if current_spread_pips > max_spread:
                                    logger.warning(
                                        f"SPREAD FILTER: Skipping {signal['action']} — "
                                        f"spread {current_spread_pips:.1f} pips > max {max_spread:.1f} pips"
                                    )
                                    continue
                        except Exception as e:
                            logger.debug(f"Spread check failed: {e}")
                    
                    # TREND FOLLOWING: Market orders (BUY/SELL)
                    if signal['action'] in ['BUY', 'SELL']:
                        result = executor.place_market_order(
                            symbol=config.SYMBOL,
                            volume=signal['volume'],
                            order_type=signal['action'],
                            sl=signal['sl'],
                            tp=signal['tp'],
                            comment=signal.get('comment', '')
                        )
                        
                        if result:
                            # Track this as a Trend Following position
                            if result.get('ticket'):
                                strategy.trend_follow_tickets.add(result['ticket'])
                                # Also update StateManager for crash protection
                                state_manager.add_trend_follow_ticket(result['ticket'])
                                state_manager.reset_tf_consecutive_losses()  # Reset on successful TF entry
                            
                            tp_display = f"{signal['tp']:.2f}" if signal.get('tp') is not None else "TRAIL"
                            sl_display = f"{signal['sl']:.2f}" if signal.get('sl') is not None else "None"
                            logger.info(
                                f"TREND FOLLOW: {signal['action']} market order executed @ {signal['price']:.2f}, "
                                f"SL={sl_display}, TP={tp_display}, Ticket={result.get('ticket')}"
                            )
                    
                    # GRID TRADING: Pending orders (BUY_LIMIT/SELL_LIMIT)
                    elif 'LIMIT' in signal['action']:
                        result = executor.place_pending_order(
                            symbol=config.SYMBOL,
                            volume=signal['volume'],
                            order_type=signal['action'],
                            price=signal['price'],
                            sl=signal['sl'],
                            tp=signal['tp'],
                            comment=signal.get('comment', '')
                        )
                        
                        if result:
                            logger.info(f"GRID: Pending order placed: {signal['action']} @ {signal['price']:.2f}")
            
            # Log status every 10 iterations (or first 3 for debugging)
            if iteration <= 3 or iteration % 10 == 0:
                logger.info(
                    f"[Iter {iteration}] Status: Price=${current_price:.2f}, "
                    f"Balance=${current_balance:,.2f}, "
                    f"Positions={len(mt5_positions)}, "
                    f"Pending={len(mt5_pending)}/{config.MAX_PENDING_ORDERS}, "
                    f"Regime={strategy.current_regime}"
                )
            
            maybe_sync_history(iteration, executor, trade_history_logger, ml_params)

            save_periodic_state(
                iteration,
                state_manager,
                last_grid_update,
                last_retrain_check,
                last_prediction_timestamp,
                last_predicted_atr,
                last_predicted_regime,
                ml_params,
                last_known_positions,
                strategy,
            )
            
            # Sleep before next iteration
            time.sleep(5)  # 5 seconds
    
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received, shutting down...")
        exit_code = EXIT_CODE_USER_STOP  # User stop, no restart
    
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        exit_code = EXIT_CODE_CRASH  # Crash, recommend restart
    
    finally:
        # Cleanup
        # Stop cloud reporter worker thread (flush pending operations)
        try:
            cloud.stop(timeout=5.0)
        except:
            pass  # cloud may not be defined if init failed early
        
        executor.disconnect()
        logger.info("Bot stopped")
    
    # Return appropriate exit code
    # Check if we exited due to equity stop (set by break in main loop)
    if equity_stop_triggered:
        return EXIT_CODE_EQUITY_STOP
    
    return exit_code


def main():
    """
    Main entry point
    
    Parse command line arguments and run appropriate mode
    """
    parser = argparse.ArgumentParser(
        description="Adaptive M1 Gold Grid Bot - Professional MT5 Trading System"
    )
    
    parser.add_argument(
        '--mode',
        type=str,
        choices=['backtest', 'live'],
        default='live',
        help='Trading mode: backtest or live (default: live with auto-init)'
    )
    
    parser.add_argument(
        '--train-ml',
        action='store_true',
        help='Train ML model before running (requires historical data)'
    )
    
    parser.add_argument(
        '--balance',
        type=float,
        default=None,
        help='Override initial balance (default: auto-detect from MT5 in live mode)'
    )
    
    parser.add_argument(
        '--sync-history',
        type=int,
        default=None,
        metavar='DAYS',
        help='Sync trade history from MT5 for specified days and exit'
    )
    
    args = parser.parse_args()
    
    # Handle sync-history command
    if args.sync_history is not None:
        logger.info(f"Syncing trade history from MT5 (last {args.sync_history} days)...")
        executor = MT5Executor()
        if executor.connect():
            trade_logger = get_trade_logger()
            result = executor.sync_trade_history_from_mt5(
                trade_logger, 
                days_back=args.sync_history,
                current_regime='NOT_SPECIFIED',
                current_session='NOT_SPECIFIED'
            )
            logger.info(f"Sync complete: {result['synced']} trades found, {result['added']} added")
            
            # Also show recent trades from MT5
            print("\n[MT5 HISTORY] Recent closed trades from MT5:")
            print("-" * 80)
            mt5_history = executor.get_closed_positions_history(days_back=args.sync_history, symbol=config.SYMBOL)
            for trade in mt5_history[:10]:  # Show last 10
                print(f"  {trade['exit_time'][:19]} | {trade['type']:4} | "
                      f"Entry: {trade['entry_price']:.2f} -> Exit: {trade['exit_price']:.2f} | "
                      f"P/L: ${trade['profit_usd']:+.2f} ({trade['profit_pips']:+.1f} pips) | {trade['outcome']}")
            if len(mt5_history) > 10:
                print(f"  ... and {len(mt5_history) - 10} more trades")
            
            executor.disconnect()
        else:
            logger.error("Failed to connect to MT5")
        return
    
    # Determine mode
    mode = args.mode.upper()
    
    # Auto-init live parameters if in live mode and balance not specified
    if mode == config.MODE_LIVE and args.balance is None:
        live_params = auto_init_live_params()
        if live_params:
            config.INITIAL_BALANCE = live_params['balance']
            logger.info(f"Auto-initialized live mode with balance: ${live_params['balance']:,.2f}")
        else:
            logger.warning("Auto-init failed, using default balance from config.py")
    elif args.balance:
        config.INITIAL_BALANCE = args.balance
        logger.info(f"Initial balance overridden to: ${args.balance:,.2f}")
    
    # Train ML model if requested
    if args.train_ml:
        logger.info("Training ML model...")
        from data_provider import DataProvider
        from ml_regime import get_ml_predictor
        
        dp = DataProvider(mode=config.MODE_BACKTEST)
        data = dp.load_csv_data()
        
        if not data.empty:
            # Online learning không cần trong training mode (batch training)
            predictor = get_ml_predictor(online_learning_engine=None)  # Factory: V1 or V2
            metrics = predictor.train_model(data)
            logger.info(f"ML Training complete: R^2={metrics['test_r2']:.4f}")
        else:
            logger.error("Failed to load data for ML training")
            return
    
    # Run appropriate mode
    logger.info(f"Starting in {mode} mode...")
    
    if mode == config.MODE_BACKTEST:
        success = run_backtest_mode()
        return EXIT_CODE_SUCCESS if success else EXIT_CODE_ERROR
    elif mode == config.MODE_LIVE:
        # Chạy thẳng live mode (không hỏi confirm)
        # run_live_mode() now returns exit code directly
        exit_code = run_live_mode()
        
        # Log exit code for debugging
        exit_names = {
            EXIT_CODE_SUCCESS: "SUCCESS",
            EXIT_CODE_ERROR: "ERROR", 
            EXIT_CODE_EQUITY_STOP: "EQUITY_STOP",
            EXIT_CODE_USER_STOP: "USER_STOP",
            EXIT_CODE_INTENTIONAL: "INTENTIONAL",
            EXIT_CODE_MT5_CONNECTION: "MT5_CONNECTION",
            EXIT_CODE_CRASH: "CRASH"
        }
        logger.info(f"Exit code: {exit_code} ({exit_names.get(exit_code, 'UNKNOWN')})")
        return exit_code
    else:
        logger.error(f"Invalid mode: {mode}")
        return EXIT_CODE_ERROR


if __name__ == "__main__":
    sys.exit(main())
