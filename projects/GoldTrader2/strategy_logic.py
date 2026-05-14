"""
Adaptive M1 Gold Grid Bot - Strategy Logic Module
Core trading engine shared between backtest and live execution
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import config
import utils
from risk_manager import RiskManager
from ml_regime import MLRegimePredictor, get_ml_predictor
from state_manager import get_state_manager

# Import Adaptive Parameter Engine for data-driven parameters
try:
    from learning_engine import get_adaptive_engine
except ImportError:
    get_adaptive_engine = None

logger = utils.setup_logging()

class GridStrategy:
    """
    Core Grid Trading Strategy
    
    Features:
    1. Dynamic grid levels based on ML predictions
    2. Trailing pending orders (update prices to M1 close)
    3. Breakeven management (+15 pips)
    4. Trailing stop
    5. Multi-layer grid with individualized SL/TP
    """
    
    def __init__(self, risk_manager, ml_predictor=None):
        """
        Initialize Grid Strategy
        risk_manager: RiskManager instance
        ml_predictor: MLRegimePredictor instance (optional)
        """
        self.risk_manager = risk_manager
        self.ml_predictor = ml_predictor or MLRegimePredictor()
        self.logger = logger
        
        # Initialize State Manager for persistent state
        self.state_manager = get_state_manager()
        
        # Grid state
        self.grid_levels = {'BUY': [], 'SELL': []}
        self.pending_orders = []  # List of pending order dictionaries
        self.open_positions = []  # List of open position dictionaries
        
        # Current grid parameters (will be updated by ML)
        self.current_grid_step = config.BASE_GRID_STEP_PIPS
        self.current_tp = config.BASE_TP_PIPS
        self.current_sl = config.BASE_SL_PIPS  # Dynamic SL based on session
        self.current_regime = 'SIDEWAYS'
        self.current_near_fill_threshold = config.NEAR_FILL_THRESHOLD_PIPS  # ATR-based when enabled
        
        # Load persistent state from StateManager (survives restart)
        self.previous_regime = self.state_manager.get_previous_regime()
        self.previous_trend_direction = self.state_manager.get_previous_trend_direction()
        self.trend_follow_tickets = self.state_manager.get_trend_follow_tickets()
        
        self.current_max_positions = 2
        self.current_session = 'UNKNOWN'
        
        # Trailing pending order tracking
        self.candle_counter = 0
        
        # Track grid pause state to avoid log spam
        self._grid_paused_logged = False
        
        # =====================================================================
        # TREND CONFLICT COOLDOWN (prevents log spam when M5/M30 trends conflict)
        # When TF signal is blocked due to trend conflict, wait before trying again
        # =====================================================================
        self._tf_conflict_cooldown_until = None  # datetime when cooldown ends
        self._tf_conflict_count = 0  # consecutive conflicts
        self._tf_conflict_logged = False  # avoid spam logging
        
        # =====================================================================
        # REGIME GRACE PERIOD (Flexible Bot - prevents premature TF exits)
        # When regime changes, wait N candles before closing TF positions
        # =====================================================================
        self._regime_change_detected_at = None  # Candle count when regime change detected
        self._grace_period_candles_elapsed = 0  # Candles since regime change
        
        self.logger.info(
            f"Grid Strategy initialized from persistent state: "
            f"regime={self.previous_regime}, trend={self.previous_trend_direction}, "
            f"TF_tickets={len(self.trend_follow_tickets)}"
        )
    
    # ========================================
    # ATR-BASED PARAMETER CALCULATION (Flexible Bot)
    # ========================================
    
    def calculate_atr_based_params(self, market_data):
        """
        Calculate ATR-based dynamic parameters for grid trading.
        
        Phase 2: FULLY ADAPTIVE — clamps are ATR-relative, not fixed pips.
        This ensures parameters stay proportional as gold price rises/falls.
        
        Clamping hierarchy (innermost wins):
          1. ATR × multiplier (primary calculation)
          2. ATR × min/max_atr_mult (adaptive clamp — scales with volatility)
          3. Absolute MIN/MAX pips (safety net — only hit at extreme edge cases)
        
        Args:
            market_data: DataFrame with ATR indicator
            
        Returns:
            dict with keys: grid_step, sl_pips, tp_pips, near_fill_threshold, atr_pips
            Returns None if ATR data unavailable or ATR_BASED_GRID_ENABLED=False
        """
        if not config.ATR_BASED_GRID_ENABLED:
            return None
        
        if market_data is None or market_data.empty:
            return None
        
        # Get ATR value
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        if atr_col not in market_data.columns:
            self.logger.warning(f"ATR column '{atr_col}' not found in market data")
            return None
        
        atr_raw = market_data[atr_col].iloc[-1]
        if pd.isna(atr_raw) or atr_raw <= 0:
            self.logger.warning(f"Invalid ATR value: {atr_raw}")
            return None
        
        # Convert ATR to pips (1.0 raw = 100 pips for XAUUSD)
        atr_pips = utils.price_to_pips(atr_raw)
        
        # =====================================================================
        # PHASE 2: ATR-RELATIVE CLAMPING
        # Instead of fixed pip clamps (which break when gold price rises),
        # clamps are expressed as multiples of ATR → always proportional.
        # Absolute MIN/MAX are only safety nets for edge cases (ATR=0, data gaps).
        # =====================================================================
        
        # Grid Step
        grid_step = atr_pips * config.GRID_STEP_ATR_MULT
        atr_step_min = atr_pips * getattr(config, 'GRID_STEP_MIN_ATR_MULT', 0.08)
        atr_step_max = atr_pips * getattr(config, 'GRID_STEP_MAX_ATR_MULT', 1.2)
        grid_step = max(atr_step_min, min(grid_step, atr_step_max))
        grid_step = max(config.GRID_STEP_MIN, min(grid_step, config.GRID_STEP_MAX))
        
        # SL
        sl_pips = atr_pips * config.GRID_SL_ATR_MULT
        atr_sl_min = atr_pips * getattr(config, 'GRID_SL_MIN_ATR_MULT', 0.3)
        atr_sl_max = atr_pips * getattr(config, 'GRID_SL_MAX_ATR_MULT', 1.5)
        sl_pips = max(atr_sl_min, min(sl_pips, atr_sl_max))
        sl_pips = max(config.GRID_SL_MIN, min(sl_pips, config.GRID_SL_MAX))
        
        # TP
        tp_pips = atr_pips * config.GRID_TP_ATR_MULT
        atr_tp_min = atr_pips * getattr(config, 'GRID_TP_MIN_ATR_MULT', 0.4)
        atr_tp_max = atr_pips * getattr(config, 'GRID_TP_MAX_ATR_MULT', 2.5)
        tp_pips = max(atr_tp_min, min(tp_pips, atr_tp_max))
        tp_pips = max(config.GRID_TP_MIN, min(tp_pips, config.GRID_TP_MAX))
        
        # Near-fill (unchanged — already ATR-based with tight bounds)
        near_fill = atr_pips * config.NEAR_FILL_ATR_MULT
        near_fill = max(config.NEAR_FILL_MIN, min(near_fill, config.NEAR_FILL_MAX))
        
        self.logger.info(
            f"ATR-BASED PARAMS: ATR={atr_pips:.1f} pips | "
            f"Step={grid_step:.1f} [{atr_step_min:.0f}-{atr_step_max:.0f}] | "
            f"SL={sl_pips:.1f} [{atr_sl_min:.0f}-{atr_sl_max:.0f}] | "
            f"TP={tp_pips:.1f} [{atr_tp_min:.0f}-{atr_tp_max:.0f}] | "
            f"NearFill={near_fill:.1f}"
        )
        
        # Store ATR for other components (e.g., spread filter in main.py)
        self.current_atr_pips = atr_pips
        
        return {
            'grid_step': grid_step,
            'sl_pips': sl_pips,
            'tp_pips': tp_pips,
            'near_fill_threshold': near_fill,
            'atr_pips': atr_pips
        }
    
    def check_minimum_hold_time(self, position, reason="exit"):
        """
        Check if position meets minimum hold time requirement.
        
        Prevents closing positions that were just opened (<60s ago) to avoid
        scalp losses from rapid market noise. Only enforced for non-SL exits.
        
        Args:
            position: Position dict with 'time' field (open timestamp)
            reason: Reason for checking (for logging)
            
        Returns:
            (can_close: bool, hold_seconds: float, remaining_seconds: float)
        """
        if not config.MIN_HOLD_TIME_ENABLED:
            return True, 0, 0
        
        open_time = position.get('time')
        if not open_time:
            # No open time available, allow close
            return True, 0, 0
        
        # Convert open_time to datetime if it's a timestamp
        if isinstance(open_time, (int, float)):
            open_dt = datetime.fromtimestamp(open_time)
        elif isinstance(open_time, datetime):
            open_dt = open_time
        else:
            # Unknown format, allow close
            return True, 0, 0
        
        # Calculate hold time
        now = datetime.now()
        hold_seconds = (now - open_dt).total_seconds()
        remaining = config.MIN_HOLD_TIME_SECONDS - hold_seconds
        
        if hold_seconds < config.MIN_HOLD_TIME_SECONDS:
            ticket = position.get('ticket', 'unknown')
            self.logger.debug(
                f"MIN HOLD TIME: Position #{ticket} held for {hold_seconds:.0f}s, "
                f"need {remaining:.0f}s more (reason: {reason})"
            )
            return False, hold_seconds, remaining
        
        return True, hold_seconds, 0
    
    def calculate_atr_based_tf_trailing(self, market_data):
        """
        Calculate ATR-based TF trailing stop parameters.
        
        Replaces fixed pip values with ATR-scaled trailing distances that adapt
        to market volatility.
        
        Args:
            market_data: DataFrame with ATR indicator
            
        Returns:
            dict with BE and step activation/distance values, or None if disabled
        """
        if not config.TF_TRAILING_ATR_BASED:
            return None
        
        if market_data is None or market_data.empty:
            return None
        
        # Get ATR value
        atr_col = f'atr_{config.FEATURE_ATR_SHORT_PERIOD}'
        if atr_col not in market_data.columns:
            return None
        
        atr_raw = market_data[atr_col].iloc[-1]
        if pd.isna(atr_raw) or atr_raw <= 0:
            return None
        
        # Convert ATR to pips
        atr_pips = utils.price_to_pips(atr_raw)
        
        # Calculate ATR-based trailing parameters
        be_act = atr_pips * config.TF_BE_ATR_MULT
        be_lock = atr_pips * config.TF_BE_LOCK_ATR_MULT
        s1_act = atr_pips * config.TF_S1_ACT_ATR_MULT
        s1_trail = atr_pips * config.TF_S1_TRAIL_ATR_MULT
        s2_act = atr_pips * config.TF_S2_ACT_ATR_MULT
        s2_trail = atr_pips * config.TF_S2_TRAIL_ATR_MULT
        s3_act = atr_pips * config.TF_S3_ACT_ATR_MULT
        s3_trail = atr_pips * config.TF_S3_TRAIL_ATR_MULT
        
        self.logger.debug(
            f"ATR-BASED TF TRAILING: ATR={atr_pips:.1f} pips | "
            f"BE={be_act:.0f}/{be_lock:.0f} | S1={s1_act:.0f}/{s1_trail:.0f} | "
            f"S2={s2_act:.0f}/{s2_trail:.0f} | S3={s3_act:.0f}/{s3_trail:.0f}"
        )
        
        return {
            'be_activation': be_act,
            'be_lock': be_lock,
            's1_activation': s1_act,
            's1_distance': s1_trail,
            's2_activation': s2_act,
            's2_distance': s2_trail,
            's3_activation': s3_act,
            's3_distance': s3_trail,
            'atr_pips': atr_pips
        }
    
    # ========================================
    # GRID LEVEL CALCULATION
    # ========================================
    
    def calculate_grid_levels(self, current_price, ml_params=None, num_levels=5, market_data=None):
        """
        Calculate grid levels around current price with Smart Gap
        
        Grid Structure:
        SELL levels: price + step, price + 2*step, ...
        BUY levels:  price - step, price - 2*step, ...
        
        Smart Gap: Grid step expands when price is extended (|Z-Score| > 1)
        Session Adjustment: Grid step adjusted by current session multiplier
        ATR-Based (NEW): Dynamic params based on actual volatility
        
        current_price: current market price
        ml_params: dict with grid_step_pips from ML (optional)
        num_levels: number of grid levels on each side
        market_data: DataFrame with indicators (for Z-Score Smart Gap and ATR)
        Returns: dict with 'BUY' and 'SELL' grid levels
        """
        # =====================================================================
        # FLEXIBLE BOT PHASE 1: ATR-BASED DYNAMIC PARAMETERS
        # Calculate ATR-driven params first (highest priority)
        # =====================================================================
        atr_params = self.calculate_atr_based_params(market_data)
        
        if atr_params:
            # Use ATR-based parameters (flexible mode)
            base_grid_step = atr_params['grid_step']
            base_tp = atr_params['tp_pips']
            base_sl = atr_params['sl_pips']
            self.logger.debug(
                f"Using ATR-based parameters: Step={base_grid_step:.1f}, "
                f"TP={base_tp:.1f}, SL={base_sl:.1f}"
            )
        else:
            # Fallback to ML params or defaults (legacy mode)
            if ml_params and 'grid_step_pips' in ml_params:
                base_grid_step = ml_params['grid_step_pips']
                base_tp = ml_params.get('tp_pips', self.current_tp)
            else:
                base_grid_step = self.current_grid_step
                base_tp = self.current_tp
            
            base_sl = config.BASE_SL_PIPS  # Legacy SL
            self.logger.debug(
                f"Using legacy parameters: Step={base_grid_step:.1f}, "
                f"TP={base_tp:.1f}, SL={base_sl:.1f}"
            )
        
        ml_max_positions = ml_params.get('max_positions', 2) if ml_params else 2
        
        # Apply Session-Specific Adjustment
        adjusted_grid, adjusted_tp, adjusted_sl, max_positions, session_name = utils.get_session_adjusted_params(
            base_grid_step, base_tp, ml_max_positions, base_sl
        )
        
        # Apply Smart Gap (Z-Score based expansion)
        grid_step = self.apply_smart_gap(adjusted_grid, market_data)
        
        # Update stored params
        self.current_grid_step = grid_step
        self.current_tp = adjusted_tp
        self.current_sl = adjusted_sl
        self.current_max_positions = max_positions
        self.current_session = session_name
        
        # Update near-fill threshold (ATR-based if available)
        if atr_params:
            self.current_near_fill_threshold = atr_params['near_fill_threshold']
        else:
            self.current_near_fill_threshold = config.NEAR_FILL_THRESHOLD_PIPS
        
        # Convert pips to price
        step_price = utils.pips_to_price(grid_step)
        
        # Calculate levels
        buy_levels = [current_price - (i + 1) * step_price for i in range(num_levels)]
        sell_levels = [current_price + (i + 1) * step_price for i in range(num_levels)]
        
        self.grid_levels = {
            'BUY': sorted(buy_levels, reverse=True),  # Descending
            'SELL': sorted(sell_levels)  # Ascending
        }
        
        self.logger.info(
            f"Grid levels calculated: Step={grid_step:.1f} pips, TP={adjusted_tp:.1f} pips, "
            f"SL={adjusted_sl:.1f} pips, Session={session_name}, MaxPos={max_positions}, "
            f"BUY={len(buy_levels)}, SELL={len(sell_levels)}"
        )
        
        return self.grid_levels
    
    def apply_smart_gap(self, base_step, market_data):
        """
        Apply Smart Gap: expand grid when price is extended (high |Z-Score|)
        
        When |Z| > 1: Grid expands to avoid catching falling knife
        Formula: step = base × (1 + |Z| × 0.3)
        
        Example:
        - Z = 0: step = base × 1.0
        - Z = 2: step = base × 1.6
        - Z = 3: step = base × 1.9
        
        Returns: adjusted grid step
        """
        if not config.SMART_GAP_ENABLED:
            return base_step
        
        if market_data is None or market_data.empty:
            return base_step
        
        zscore_col = f'zscore_{config.ZSCORE_PERIOD}'
        if zscore_col not in market_data.columns:
            return base_step
        
        zscore = market_data[zscore_col].iloc[-1]
        
        if pd.isna(zscore):
            return base_step
        
        z_abs = abs(zscore)
        
        # Only apply expansion when Z-Score exceeds minimum
        if z_abs < config.SMART_GAP_MIN_ZSCORE:
            return base_step
        
        # Calculate multiplier (capped at max)
        multiplier = 1.0 + (z_abs * config.SMART_GAP_ZSCORE_MULTIPLIER)
        multiplier = min(multiplier, config.SMART_GAP_MAX_MULTIPLIER)
        
        smart_step = base_step * multiplier
        
        self.logger.debug(
            f"Smart Gap: Z={zscore:.2f}, Step={base_step:.1f}x{multiplier:.2f}={smart_step:.1f}"
        )
        
        return smart_step
    
    def check_mtf_confluence(self, signal_type, m30_data, mtf_strict_mode=None):
        """
        Multi-Timeframe Confluence Filter
        
        Check if signal aligns with higher timeframe (M30) trend direction
        This prevents counter-trend trades in strong M30 trends
        
        signal_type: 'BUY_LIMIT' or 'SELL_LIMIT'
        m30_data: DataFrame with MTF data (M30) including EMA
        mtf_strict_mode: override strict mode (from ml_params adaptive settings)
        
        Returns: (allowed: bool, reason: str)
        """
        # Use adaptive strict mode if provided, otherwise use config
        if mtf_strict_mode is None:
            mtf_strict_mode = config.MTF_STRICT_MODE
        
        if m30_data is None or m30_data.empty:
            return True, f"No {config.MTF_TIMEFRAME} data available"
        
        ema_col = f'ema_{config.MTF_EMA_PERIOD}'
        
        # Calculate EMA if not present
        if ema_col not in m30_data.columns:
            from data_provider import DataProvider
            m30_data = DataProvider.calculate_ema(m30_data, config.MTF_EMA_PERIOD)
            
            if ema_col not in m30_data.columns:
                return True, f"Cannot calculate {config.MTF_TIMEFRAME} EMA"
        
        current_price = m30_data['close'].iloc[-1]
        m30_ema = m30_data[ema_col].iloc[-1]
        
        if pd.isna(m30_ema):
            return True, f"{config.MTF_TIMEFRAME} EMA is NaN"
        
        price_above_ema = current_price > m30_ema
        ema_distance_pips = utils.price_to_pips(abs(current_price - m30_ema))
        
        mtf_label = f"{config.MTF_TIMEFRAME} EMA{config.MTF_EMA_PERIOD}"
        
        if signal_type == 'BUY_LIMIT':
            if price_above_ema:
                return True, f"BUY allowed: Price above {mtf_label} (+{ema_distance_pips:.0f} pips)"
            else:
                if mtf_strict_mode:
                    return False, f"BUY blocked: Price below {mtf_label} (-{ema_distance_pips:.0f} pips) [MTF Strict]"
                else:
                    return True, f"BUY warning: Price below {mtf_label} (-{ema_distance_pips:.0f} pips)"
        
        else:  # SELL_LIMIT
            if not price_above_ema:
                return True, f"SELL allowed: Price below {mtf_label} (-{ema_distance_pips:.0f} pips)"
            else:
                if mtf_strict_mode:
                    return False, f"SELL blocked: Price above {mtf_label} (+{ema_distance_pips:.0f} pips) [MTF Strict]"
                else:
                    return True, f"SELL warning: Price above {mtf_label} (+{ema_distance_pips:.0f} pips)"
    
    def get_mtf_trend_direction(self, m30_data):
        """
        Get MTF trend direction based on EMA
        
        m30_data: DataFrame with MTF data (M30)
        Returns: 'BULLISH', 'BEARISH', or 'NEUTRAL'
        """
        if m30_data is None or m30_data.empty:
            return 'NEUTRAL'
        
        ema_col = f'ema_{config.MTF_EMA_PERIOD}'
        if ema_col not in m30_data.columns:
            return 'NEUTRAL'
        
        current_price = m30_data['close'].iloc[-1]
        m30_ema = m30_data[ema_col].iloc[-1]
        
        if pd.isna(m30_ema):
            return 'NEUTRAL'
        
        return 'BULLISH' if current_price > m30_ema else 'BEARISH'
    
    def _handle_tf_conflict(self, signal_type, reason):
        """
        Handle Trend Follow signal conflict with cooldown to prevent log spam
        
        When M5 and M30 trends conflict, this method:
        1. Logs a warning (but only once per cooldown period)
        2. Increments conflict counter
        3. If too many conflicts, enables cooldown (5 min break)
        
        signal_type: 'BUY' or 'SELL'
        reason: description of the conflict
        """
        self._tf_conflict_count += 1
        
        # Log only first occurrence and when entering cooldown
        if not self._tf_conflict_logged:
            self.logger.warning(
                f"TREND_FOLLOW {signal_type} BLOCKED: {reason}. "
                f"Conflict count: {self._tf_conflict_count}"
            )
            self._tf_conflict_logged = True
        
        # After 5 consecutive conflicts, enable 5-minute cooldown
        if self._tf_conflict_count >= 5:
            cooldown_minutes = 5
            self._tf_conflict_cooldown_until = datetime.now() + timedelta(minutes=cooldown_minutes)
            self.logger.warning(
                f"TREND CONFLICT COOLDOWN: {self._tf_conflict_count} consecutive M1/{config.MTF_TIMEFRAME} conflicts. "
                f"Pausing TF signals for {cooldown_minutes} minutes until trends realign."
            )
            self._tf_conflict_logged = False  # Reset for next cooldown period
    
    def update_grid_params_from_ml(self, market_data):
        """
        Update grid parameters from ML predictions
        
        market_data: DataFrame with latest market data
        Returns: updated ML parameters dict
        """
        try:
            ml_params = self.ml_predictor.get_dynamic_grid_params(market_data)
            
            self.current_grid_step = ml_params['grid_step_pips']
            self.current_tp = ml_params['tp_pips']
            self.current_regime = ml_params['regime']
            
            self.logger.info(
                f"ML Update: Step={self.current_grid_step:.1f} pips, "
                f"TP={self.current_tp:.1f} pips, Regime={self.current_regime}"
            )
            
            return ml_params
            
        except Exception as e:
            self.logger.warning(f"Failed to get ML params: {e}")
            return {
                'grid_step_pips': config.BASE_GRID_STEP_PIPS,
                'tp_pips': config.BASE_TP_PIPS,
                'regime': 'SIDEWAYS',
                'predicted_atr': 0,
                'volatility_ratio': 1.0,
                'should_pause': False,
                'use_trend_following': False,
                'counter_trend_allowed': True,
                'max_positions': 2
            }
    
    # ========================================
    # PENDING ORDER MANAGEMENT
    # ========================================
    
    def check_near_fill_orders(self, current_price):
        """
        Near Fill Mechanism for Grid Mode
        
        Check if price is close to any pending order and return orders
        that should be executed as market orders instead of waiting.
        
        Logic:
        - If price within near_fill_threshold of BUY_LIMIT -> convert to market BUY
        - If price within near_fill_threshold of SELL_LIMIT -> convert to market SELL
        
        Near-fill threshold is ATR-based when ATR_BASED_GRID_ENABLED=True,
        otherwise uses fixed NEAR_FILL_THRESHOLD_PIPS.
        
        Benefits:
        - Prevents missing fills due to spread widening
        - Captures entry when price "almost" reaches level
        - More aggressive entry in fast-moving markets
        
        Returns: list of dicts with orders to convert to market orders
        """
        if not config.NEAR_FILL_ENABLED:
            return []
        
        if not self.pending_orders:
            return []
        
        near_fill_orders = []
        threshold_price = utils.pips_to_price(self.current_near_fill_threshold)
        
        for order in self.pending_orders:
            # Only process orders that have MT5 tickets (actually placed)
            if not order.get('ticket'):
                continue
            
            order_type = order.get('type', '')
            order_price = order.get('price', 0)
            
            # BUY_LIMIT: Execute when price drops close to order price
            if order_type == 'BUY_LIMIT':
                distance = current_price - order_price  # Positive when price above order
                if 0 < distance <= threshold_price:
                    # Price is close to pending order, convert to market
                    near_fill_orders.append({
                        'ticket': order['ticket'],
                        'action': 'BUY',  # Convert to market order
                        'original_action': order_type,
                        'order_price': order_price,
                        'current_price': current_price,
                        'distance_pips': utils.price_to_pips(distance),
                        'sl': order.get('sl'),
                        'tp': order.get('tp'),
                        'volume': order.get('volume', config.MIN_LOT_SIZE),
                        'comment': f"NearFill_{order.get('comment', 'GRID')}"
                    })
                    self.logger.info(
                        f"NEAR FILL: BUY_LIMIT @ {order_price:.2f} -> Market BUY "
                        f"(price {current_price:.2f} within {utils.price_to_pips(distance):.1f} pips)"
                    )
            
            # SELL_LIMIT: Execute when price rises close to order price
            elif order_type == 'SELL_LIMIT':
                distance = order_price - current_price  # Positive when price below order
                if 0 < distance <= threshold_price:
                    # Price is close to pending order, convert to market
                    near_fill_orders.append({
                        'ticket': order['ticket'],
                        'action': 'SELL',  # Convert to market order
                        'original_action': order_type,
                        'order_price': order_price,
                        'current_price': current_price,
                        'distance_pips': utils.price_to_pips(distance),
                        'sl': order.get('sl'),
                        'tp': order.get('tp'),
                        'volume': order.get('volume', config.MIN_LOT_SIZE),
                        'comment': f"NearFill_{order.get('comment', 'GRID')}"
                    })
                    self.logger.info(
                        f"NEAR FILL: SELL_LIMIT @ {order_price:.2f} -> Market SELL "
                        f"(price {current_price:.2f} within {utils.price_to_pips(distance):.1f} pips)"
                    )
        
        return near_fill_orders
    
    def create_pending_order(self, order_type, price, volume, sl, tp, comment=""):
        """
        Create a pending order
        
        order_type: 'BUY_LIMIT' or 'SELL_LIMIT'
        price: pending order price
        volume: lot size
        sl: stop loss price
        tp: take profit price
        comment: order comment
        Returns: pending order dict
        """
        order = {
            'type': order_type,
            'price': price,
            'volume': volume,
            'sl': sl,
            'tp': tp,
            'comment': comment,
            'timestamp': datetime.now(),
            'ticket': None  # Will be set by execution module
        }
        
        self.pending_orders.append(order)
        
        sl_display = f"{sl:.2f}" if sl is not None else "None"
        tp_display = f"{tp:.2f}" if tp is not None else "None"
        self.logger.debug(
            f"Pending order created: {order_type} @ {price:.2f}, "
            f"Volume={volume}, SL={sl_display}, TP={tp_display}"
        )
        
        return order
    
    def update_pending_orders(self, m1_close):
        """
        Trailing Pending Orders Feature
        
        Update pending order prices to follow M1 candle close
        This minimizes entry gap when grid level is triggered
        
        Logic:
        - If pending order hasn't been triggered
        - Update price to current M1 close (with grid step offset)
        - Recalculate SL and TP
        
        m1_close: current M1 candle close price
        """
        if not config.TRAILING_PENDING_ENABLED:
            return
        
        # Only update every N candles
        self.candle_counter += 1
        if self.candle_counter % config.TRAILING_UPDATE_FREQUENCY != 0:
            return
        
        for order in self.pending_orders[:]:  # Iterate over copy
            if order['ticket'] is not None:
                # Order already placed in MT5, skip
                continue
            
            old_price = order['price']
            
            # Calculate new price based on M1 close
            if order['type'] == 'BUY_LIMIT':
                # BUY_LIMIT should be below current price
                new_price = m1_close - utils.pips_to_price(self.current_grid_step)
                if new_price >= m1_close:
                    continue  # Don't trail if price would be invalid
                
                # Update SL and TP (dynamic SL based on session)
                sl_pips = self.current_sl
                tp_pips = self.current_tp
                
                new_sl = new_price - utils.pips_to_price(sl_pips)
                new_tp = new_price + utils.pips_to_price(tp_pips)
                
            elif order['type'] == 'SELL_LIMIT':
                # SELL_LIMIT should be above current price
                new_price = m1_close + utils.pips_to_price(self.current_grid_step)
                if new_price <= m1_close:
                    continue
                
                sl_pips = self.current_sl  # Dynamic SL based on session
                tp_pips = self.current_tp
                
                new_sl = new_price + utils.pips_to_price(sl_pips)
                new_tp = new_price - utils.pips_to_price(tp_pips)
            
            else:
                continue
            
            # Update order
            order['price'] = new_price
            order['sl'] = new_sl
            order['tp'] = new_tp
            
            self.logger.debug(
                f"Trailing pending: {order['type']} "
                f"{old_price:.2f} -> {new_price:.2f}"
            )
    
    # ========================================
    # POSITION MANAGEMENT
    # ========================================
    
    def check_breakeven(self, positions, current_price):
        """
        Move stop loss to breakeven when profit reaches threshold
        
        Breakeven Logic:
        - When position profit >= BREAKEVEN_TRIGGER_PIPS (adaptive: 10-30 pips)
        - Move SL to entry price + BREAKEVEN_LOCK_PIPS (adaptive: 5-15 pips)
        
        ADAPTIVE: Uses data-driven BE settings from learning engine
        
        positions: list of position dicts
        current_price: current market price
        Returns: list of positions that need SL modification
        """
        positions_to_modify = []
        
        # Load adaptive parameters from learning engine
        adaptive_params = {}
        if get_adaptive_engine is not None:
            try:
                adaptive_engine = get_adaptive_engine()
                adaptive_params = adaptive_engine.get_adaptive_config()
            except Exception as e:
                self.logger.debug(f"Could not load adaptive params for breakeven: {e}")
        
        # Use adaptive BE settings if available, otherwise use config defaults
        breakeven_trigger = adaptive_params.get('BREAKEVEN_TRIGGER_PIPS', config.BREAKEVEN_TRIGGER_PIPS)
        breakeven_lock = adaptive_params.get('BREAKEVEN_LOCK_PIPS', config.BREAKEVEN_LOCK_PIPS)
        
        # Safety bounds (in case adaptive params go out of range)
        breakeven_trigger = max(config.BREAKEVEN_TRIGGER_MIN, min(config.BREAKEVEN_TRIGGER_MAX, breakeven_trigger))
        breakeven_lock = max(config.BREAKEVEN_LOCK_MIN, min(config.BREAKEVEN_LOCK_MAX, breakeven_lock))
        
        for pos in positions:
            # Check if already at breakeven
            if pos.get('breakeven_set', False):
                continue
            
            entry_price = pos['price_open']
            current_sl = pos['sl']
            order_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
            
            # Calculate current profit in pips
            if order_type == 'BUY':
                profit_pips = utils.price_to_pips(current_price - entry_price)
                breakeven_sl = entry_price + utils.pips_to_price(breakeven_lock)
                
                # Only move SL up, not down; AND SL must stay below current price
                if profit_pips >= breakeven_trigger and breakeven_sl > current_sl and breakeven_sl < current_price:
                    pos['sl'] = breakeven_sl
                    pos['breakeven_set'] = True
                    positions_to_modify.append(pos)
                    
                    self.logger.info(
                        f"Breakeven triggered: BUY position #{pos.get('ticket', 'N/A')}, "
                        f"Profit={profit_pips:.1f} pips, SL moved to {breakeven_sl:.2f}"
                    )
            
            elif order_type == 'SELL':
                profit_pips = utils.price_to_pips(entry_price - current_price)
                breakeven_sl = entry_price - utils.pips_to_price(breakeven_lock)
                
                # Only move SL down, not up (SL=0 means no SL set, always allow); AND SL must stay above current price
                effective_sl = current_sl if current_sl > 0 else float('inf')
                if profit_pips >= breakeven_trigger and breakeven_sl < effective_sl and breakeven_sl > current_price:
                    pos['sl'] = breakeven_sl
                    pos['breakeven_set'] = True
                    positions_to_modify.append(pos)
                    
                    self.logger.info(
                        f"Breakeven triggered: SELL position #{pos.get('ticket', 'N/A')}, "
                        f"Profit={profit_pips:.1f} pips, SL moved to {breakeven_sl:.2f}"
                    )
        
        return positions_to_modify
    
    def apply_trailing_stop(self, positions, current_price, market_data=None):
        """
        Apply trailing stop to profitable positions
        
        Trailing Stop Logic:
        - Grid positions: 15 pips activation, 8 pips distance (simple)
        - Trend Following (PURE TRAILING): Multi-step trailing SL
          With ATR_BASED enabled: Steps scale with volatility
          Legacy fixed: Step 0-3 with hardcoded pips
        - Only move SL in favorable direction
        - Update EVERY M1 candle for maximum responsiveness
        
        positions: list of position dicts
        current_price: current market price
        market_data: DataFrame with ATR indicator (optional, for ATR-based trailing)
        Returns: list of positions that need SL modification
        """
        positions_to_modify = []
        
        # Get ATR-based TF trailing params if enabled
        atr_tf_params = self.calculate_atr_based_tf_trailing(market_data)
        
        # Pure trailing config - use ATR-based if available, otherwise legacy
        pure_trailing = getattr(config, 'TF_PURE_TRAILING_ENABLED', False)
        
        if atr_tf_params:
            # ATR-based adaptive trailing
            be_activation = atr_tf_params['be_activation']
            be_lock = atr_tf_params['be_lock']
            step1_act = atr_tf_params['s1_activation']
            step1_dist = atr_tf_params['s1_distance']
            step2_act = atr_tf_params['s2_activation']
            step2_dist = atr_tf_params['s2_distance']
            step3_act = atr_tf_params['s3_activation']
            step3_dist = atr_tf_params['s3_distance']
        else:
            # Legacy fixed trailing
            be_activation = getattr(config, 'TF_TRAILING_BREAKEVEN_PIPS', 8)
            be_lock = getattr(config, 'TF_TRAILING_BREAKEVEN_LOCK', 3)
            step1_act = getattr(config, 'TF_TRAILING_STEP1_ACTIVATION', 15)
            step1_dist = getattr(config, 'TF_TRAILING_STEP1_DISTANCE', 10)
            step2_act = getattr(config, 'TF_TRAILING_STEP2_ACTIVATION', 40)
            step2_dist = getattr(config, 'TF_TRAILING_STEP2_DISTANCE', 8)
            step3_act = getattr(config, 'TF_TRAILING_STEP3_ACTIVATION', 80)
            step3_dist = getattr(config, 'TF_TRAILING_STEP3_DISTANCE', 5)
        
        for pos in positions:
            entry_price = pos['price_open']
            current_sl = pos['sl']
            order_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
            ticket = pos.get('ticket')
            
            # Determine if this is a Trend Following position
            is_trend_follow = ticket in self.trend_follow_tickets
            comment = pos.get('comment', '')
            if 'TF_BUY' in comment or 'TF_SEL' in comment:
                is_trend_follow = True
                if ticket:
                    self.trend_follow_tickets.add(ticket)
            
            # Calculate current profit in pips
            if order_type == 'BUY':
                profit_pips = utils.price_to_pips(current_price - entry_price)
            elif order_type == 'SELL':
                profit_pips = utils.price_to_pips(entry_price - current_price)
            else:
                continue
            
            # ============================================================
            # TREND FOLLOWING: Pure Stepped Trailing SL
            # ============================================================
            if is_trend_follow and pure_trailing:
                new_sl = None
                step_name = None
                
                if order_type == 'BUY':
                    # Determine trail distance based on profit level
                    if profit_pips >= step3_act:
                        new_sl = current_price - utils.pips_to_price(step3_dist)
                        step_name = f"STEP3 (trail {step3_dist}p)"
                    elif profit_pips >= step2_act:
                        new_sl = current_price - utils.pips_to_price(step2_dist)
                        step_name = f"STEP2 (trail {step2_dist}p)"
                    elif profit_pips >= step1_act:
                        new_sl = current_price - utils.pips_to_price(step1_dist)
                        step_name = f"STEP1 (trail {step1_dist}p)"
                    elif profit_pips >= be_activation:
                        new_sl = entry_price + utils.pips_to_price(be_lock)
                        step_name = f"BREAKEVEN (lock +{be_lock}p)"
                    
                    # Only move SL UP (never down) AND must stay below current price
                    if new_sl is not None and new_sl > current_sl and new_sl < current_price:
                        pos['sl'] = new_sl
                        positions_to_modify.append(pos)
                        self.logger.info(
                            f"TF Trailing [{step_name}]: BUY #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f}p, SL {current_sl:.2f} -> {new_sl:.2f}"
                        )
                
                elif order_type == 'SELL':
                    # Determine trail distance based on profit level
                    if profit_pips >= step3_act:
                        new_sl = current_price + utils.pips_to_price(step3_dist)
                        step_name = f"STEP3 (trail {step3_dist}p)"
                    elif profit_pips >= step2_act:
                        new_sl = current_price + utils.pips_to_price(step2_dist)
                        step_name = f"STEP2 (trail {step2_dist}p)"
                    elif profit_pips >= step1_act:
                        new_sl = current_price + utils.pips_to_price(step1_dist)
                        step_name = f"STEP1 (trail {step1_dist}p)"
                    elif profit_pips >= be_activation:
                        new_sl = entry_price - utils.pips_to_price(be_lock)
                        step_name = f"BREAKEVEN (lock +{be_lock}p)"
                    
                    # Only move SL DOWN (never up) AND must stay above current price
                    # SL=0 means no SL set, always allow
                    effective_sl = current_sl if current_sl > 0 else float('inf')
                    if new_sl is not None and new_sl < effective_sl and new_sl > current_price:
                        pos['sl'] = new_sl
                        positions_to_modify.append(pos)
                        self.logger.info(
                            f"TF Trailing [{step_name}]: SELL #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f}p, SL {current_sl:.2f} -> {new_sl:.2f}"
                        )
                
                continue  # Skip legacy trailing for TF
            
            # ============================================================
            # GRID / LEGACY TF: Simple trailing stop
            # ============================================================
            if is_trend_follow:
                activation_pips = config.TREND_FOLLOW_TRAILING_ACTIVATION  # 20 pips
                distance_pips = config.TREND_FOLLOW_TRAILING_DISTANCE  # 15 pips
            else:
                activation_pips = config.TRAILING_STOP_ACTIVATION_PIPS  # 15 pips
                distance_pips = config.TRAILING_STOP_DISTANCE_PIPS  # 8 pips
            
            if order_type == 'BUY':
                if profit_pips >= activation_pips:
                    trailing_sl = current_price - utils.pips_to_price(distance_pips)
                    
                    # Only move SL up AND must stay below current price
                    if trailing_sl > current_sl and trailing_sl < current_price:
                        pos['sl'] = trailing_sl
                        positions_to_modify.append(pos)
                        
                        mode = 'TF' if is_trend_follow else 'GRID'
                        self.logger.info(
                            f"Trailing SL [{mode}]: BUY #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f} pips, SL {current_sl:.2f} -> {trailing_sl:.2f}"
                        )
            
            elif order_type == 'SELL':
                if profit_pips >= activation_pips:
                    trailing_sl = current_price + utils.pips_to_price(distance_pips)
                    
                    # SL=0 means no SL set, always allow first trail; AND must stay above current price
                    effective_sl = current_sl if current_sl > 0 else float('inf')
                    if trailing_sl < effective_sl and trailing_sl > current_price:
                        pos['sl'] = trailing_sl
                        positions_to_modify.append(pos)
                        
                        mode = 'TF' if is_trend_follow else 'GRID'
                        self.logger.info(
                            f"Trailing SL [{mode}]: SELL #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f} pips, SL {current_sl:.2f} -> {trailing_sl:.2f}"
                        )
        
        return positions_to_modify
    
    def apply_trailing_tp(self, positions, current_price):
        """
        Apply trailing TP for Trend Following positions
        
        When TREND_FOLLOW_TRAILING_TP is enabled:
        - Instead of fixed TP, we trail the TP to lock more profit
        - TP moves with price, always maintaining X pips ahead
        
        NOTE: When TF_PURE_TRAILING_ENABLED=True, TF positions have NO TP (tp=0),
        so this function will skip them. Only applies in legacy mode.
        
        positions: list of position dicts
        current_price: current market price
        Returns: list of positions that need TP modification
        """
        if not config.TREND_FOLLOW_TRAILING_TP:
            return []
        
        # Pure trailing mode: TF positions have no TP, skip entirely
        if getattr(config, 'TF_PURE_TRAILING_ENABLED', False):
            return []
        
        positions_to_modify = []
        
        for pos in positions:
            entry_price = pos['price_open']
            current_tp = pos['tp']
            order_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
            ticket = pos.get('ticket')
            comment = pos.get('comment', '')
            
            # Only apply to Trend Following positions
            is_trend_follow = ticket in self.trend_follow_tickets
            if 'TF_BUY' in comment or 'TF_SEL' in comment:
                is_trend_follow = True
            
            if not is_trend_follow:
                continue
            
            # Trailing TP distance (same as original TP distance)
            tp_distance_pips = config.TREND_FOLLOW_TP_PIPS
            
            if order_type == 'BUY':
                profit_pips = utils.price_to_pips(current_price - entry_price)
                
                # Only trail TP if we're in profit and price moved significantly
                if profit_pips >= config.TREND_FOLLOW_TRAILING_ACTIVATION:
                    new_tp = current_price + utils.pips_to_price(tp_distance_pips)
                    
                    # Only move TP up (never closer to current price)
                    if new_tp > current_tp:
                        pos['tp'] = new_tp
                        positions_to_modify.append(pos)
                        
                        self.logger.info(
                            f"Trailing TP [TF]: BUY #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f} pips, TP {current_tp:.2f} -> {new_tp:.2f}"
                        )
            
            elif order_type == 'SELL':
                profit_pips = utils.price_to_pips(entry_price - current_price)
                
                if profit_pips >= config.TREND_FOLLOW_TRAILING_ACTIVATION:
                    new_tp = current_price - utils.pips_to_price(tp_distance_pips)
                    
                    # Only move TP down (never closer to current price)
                    if new_tp < current_tp:
                        pos['tp'] = new_tp
                        positions_to_modify.append(pos)
                        
                        self.logger.info(
                            f"Trailing TP [TF]: SELL #{ticket or 'N/A'}, "
                            f"Profit={profit_pips:.1f} pips, TP {current_tp:.2f} -> {new_tp:.2f}"
                        )
        
        return positions_to_modify
    
    def check_trend_follow_exit(self, positions, current_price, current_regime, trend_direction=None):
        """
        Check if Trend Following positions should be closed due to regime change or trend reversal
        
        Exit Logic:
        - If regime changes from TRENDING/STRONG_TREND to SIDEWAYS/MILD_TREND -> Close TF positions
        - If regime changes to PENDING_BREAKOUT -> ALWAYS close TF (dangerous, breakout direction unknown)
        - If trend direction reverses (BULLISH -> BEARISH or vice versa) -> Close counter-trend TF positions
        - Close TF positions that are in profit (to protect gains)
        - Keep positions that are at loss (let SL/TP handle them)
        
        positions: list of position dicts
        current_price: current market price
        current_regime: current market regime
        trend_direction: current trend direction ('BULLISH' or 'BEARISH')
        """
        positions_to_close = []
        
        # Check if regime changed from trending to non-trending
        trending_regimes = ['TRENDING', 'STRONG_TREND']
        non_trending_regimes = ['SIDEWAYS', 'MILD_TREND']
        
        # CRITICAL: PENDING_BREAKOUT is dangerous - breakout direction unknown
        is_pending_breakout = current_regime == 'PENDING_BREAKOUT'
        
        # FIX: Only trigger PENDING_BREAKOUT logic when regime CHANGES to it (not same-to-same)
        # This prevents spam logging "PENDING_BREAKOUT -> PENDING_BREAKOUT" every iteration
        is_new_pending_breakout = is_pending_breakout and self.previous_regime != 'PENDING_BREAKOUT'
        
        regime_changed_from_trend = (
            self.previous_regime in trending_regimes and 
            current_regime in non_trending_regimes
        )
        
        # NEW: Check if trend direction reversed while still in trending regime
        trend_direction_reversed = False
        if trend_direction and current_regime in trending_regimes:
            if (self.previous_trend_direction in ['BULLISH', 'BEARISH'] and 
                trend_direction != self.previous_trend_direction):
                trend_direction_reversed = True
                self.logger.warning(
                    f"TREND DIRECTION REVERSED: {self.previous_trend_direction} -> {trend_direction}!"
                )
        
        # Trigger exit if:
        # 1. Regime changed from trending to non-trending, OR
        # 2. PENDING_BREAKOUT newly detected (not when already in PENDING_BREAKOUT), OR
        # 3. Trend direction reversed (need to close counter-trend positions)
        should_check_exit = regime_changed_from_trend or is_new_pending_breakout or trend_direction_reversed
        
        # =====================================================================
        # REGIME GRACE PERIOD (Flexible Bot)
        # Don't exit TF positions immediately on regime change - wait and confirm
        # =====================================================================
        if config.REGIME_GRACE_PERIOD_ENABLED and regime_changed_from_trend:
            # Check if this is a new regime change (not continuation of grace period)
            if self._regime_change_detected_at is None:
                # New regime change detected, start grace period
                self._regime_change_detected_at = self.candle_counter
                self._grace_period_candles_elapsed = 0
                self.logger.info(
                    f"REGIME GRACE PERIOD: Started {config.REGIME_GRACE_PERIOD_CANDLES}-candle "
                    f"wait before closing TF positions (regime: {self.previous_regime} -> {current_regime})"
                )
            else:
                # Grace period already active, increment counter
                self._grace_period_candles_elapsed = self.candle_counter - self._regime_change_detected_at
            
            # Check if grace period has elapsed
            if self._grace_period_candles_elapsed < config.REGIME_GRACE_PERIOD_CANDLES:
                # Still in grace period - check if we should exit early due to loss
                if config.REGIME_GRACE_EXIT_IF_LOSS:
                    # Check each TF position - exit if in loss
                    for pos in positions:
                        ticket = pos.get('ticket')
                        if ticket not in self.trend_follow_tickets:
                            continue
                        
                        order_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
                        entry_price = pos['price_open']
                        
                        if order_type == 'BUY':
                            profit_pips = utils.price_to_pips(current_price - entry_price)
                        else:
                            profit_pips = utils.price_to_pips(entry_price - current_price)
                        
                        if profit_pips < 0:
                            positions_to_close.append(ticket)
                            self.logger.warning(
                                f"GRACE PERIOD EARLY EXIT: Closing TF #{ticket} in loss "
                                f"({profit_pips:.1f} pips) during grace period"
                            )
                            self.trend_follow_tickets.discard(ticket)
                
                # Don't check normal exits yet (still in grace period)
                remaining = config.REGIME_GRACE_PERIOD_CANDLES - self._grace_period_candles_elapsed
                self.logger.debug(
                    f"GRACE PERIOD: {remaining} candles remaining before TF exit check"
                )
                
                # Update previous states and return
                self.previous_regime = current_regime
                if trend_direction:
                    self.previous_trend_direction = trend_direction
                self._save_all_state(current_regime, trend_direction)
                return positions_to_close
            else:
                # Grace period elapsed, proceed with normal exit logic
                self.logger.info(
                    f"GRACE PERIOD ENDED: {self._grace_period_candles_elapsed} candles elapsed, "
                    f"proceeding with TF exit check"
                )
                self._regime_change_detected_at = None  # Reset for next regime change
                self._grace_period_candles_elapsed = 0
        else:
            # Grace period not enabled or not applicable, reset tracking
            if not regime_changed_from_trend:
                self._regime_change_detected_at = None
                self._grace_period_candles_elapsed = 0
        
        if not should_check_exit:
            # Update previous states
            self.previous_regime = current_regime
            if trend_direction:
                self.previous_trend_direction = trend_direction
            self._save_all_state(current_regime, trend_direction)
            return positions_to_close
        
        exit_reason_type = "REGIME CHANGE" if regime_changed_from_trend else (
            "PENDING_BREAKOUT" if is_new_pending_breakout else "TREND REVERSAL"
        )
        self.logger.warning(
            f"{exit_reason_type} DETECTED: {self.previous_regime} -> {current_regime}"
            f"{f', Direction: {self.previous_trend_direction} -> {trend_direction}' if trend_direction_reversed else ''}. "
            f"Checking TF positions for exit..."
        )
        
        for pos in positions:
            ticket = pos.get('ticket')
            comment = pos.get('comment', '')
            entry_price = pos['price_open']
            order_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
            
            # Check if this is a Trend Following position
            is_trend_follow = ticket in self.trend_follow_tickets
            if 'TF_BUY' in comment or 'TF_SEL' in comment:
                is_trend_follow = True
            
            if not is_trend_follow:
                continue
            
            # Calculate profit
            if order_type == 'BUY':
                profit_pips = utils.price_to_pips(current_price - entry_price)
            else:
                profit_pips = utils.price_to_pips(entry_price - current_price)
            
            # SPECIAL CASE 1: PENDING_BREAKOUT - Close ALL TF positions regardless of profit/loss
            if is_pending_breakout:
                # Check minimum hold time
                can_close, hold_seconds, remaining = self.check_minimum_hold_time(pos, "PENDING_BREAKOUT")
                if not can_close:
                    self.logger.debug(
                        f"  MIN HOLD: Keeping #{ticket} (held {hold_seconds:.0f}s, need {remaining:.0f}s more)"
                    )
                    continue
                
                positions_to_close.append(ticket)
                self.logger.warning(
                    f"PENDING_BREAKOUT EXIT: Closing TF position #{ticket} ({order_type}), "
                    f"Profit={profit_pips:.1f} pips, Reason=Bollinger Squeeze (breakout imminent)"
                )
                self.trend_follow_tickets.discard(ticket)
                continue
            
            # SPECIAL CASE 2: TREND REVERSAL - Close counter-trend positions
            if trend_direction_reversed:
                is_counter_trend = False
                if trend_direction == 'BEARISH' and order_type == 'BUY':
                    is_counter_trend = True  # BUY in BEARISH trend
                elif trend_direction == 'BULLISH' and order_type == 'SELL':
                    is_counter_trend = True  # SELL in BULLISH trend
                
                if is_counter_trend:
                    # Close counter-trend positions (more aggressive - close if profit >= -20 pips)
                    should_close = profit_pips >= -20
                    
                    if should_close:
                        # Check minimum hold time
                        can_close, hold_seconds, remaining = self.check_minimum_hold_time(pos, "TREND_REVERSAL")
                        if not can_close:
                            self.logger.debug(
                                f"  MIN HOLD: Keeping #{ticket} (held {hold_seconds:.0f}s, need {remaining:.0f}s more)"
                            )
                            continue
                        
                        positions_to_close.append(ticket)
                        exit_reason = "profit protection" if profit_pips > 0 else f"counter-trend cut ({profit_pips:.1f} pips)"
                        self.logger.warning(
                            f"TREND REVERSAL EXIT: Closing counter-trend TF position #{ticket} ({order_type}), "
                            f"Profit={profit_pips:.1f} pips, Reason={exit_reason}, "
                            f"New trend direction: {trend_direction}"
                        )
                        self.trend_follow_tickets.discard(ticket)
                    else:
                        self.logger.info(
                            f"TREND REVERSAL: Keeping TF position #{ticket} ({order_type}), "
                            f"Loss={abs(profit_pips):.1f} pips > 20 pips threshold, letting SL handle it"
                        )
                    continue
                else:
                    # Position is WITH the new trend - keep it
                    self.logger.info(
                        f"TREND REVERSAL: Keeping TF position #{ticket} ({order_type}) - "
                        f"aligned with new {trend_direction} trend, Profit={profit_pips:.1f} pips"
                    )
                    continue
            
            # NORMAL REGIME EXIT LOGIC (for SIDEWAYS/MILD_TREND):
            should_close = profit_pips >= -10  # Close if profit OR small loss
            
            if should_close:
                # Check minimum hold time
                can_close, hold_seconds, remaining = self.check_minimum_hold_time(pos, "REGIME_CHANGE")
                if not can_close:
                    self.logger.debug(
                        f"  MIN HOLD: Keeping #{ticket} (held {hold_seconds:.0f}s, need {remaining:.0f}s more)"
                    )
                    continue
                
                positions_to_close.append(ticket)
                exit_reason = "profit protection" if profit_pips > 0 else f"small loss cut ({profit_pips:.1f} pips)"
                self.logger.info(
                    f"REGIME EXIT: Closing TF position #{ticket} ({order_type}), "
                    f"Profit={profit_pips:.1f} pips, Reason={exit_reason}, "
                    f"Regime changed to {current_regime}"
                )
                self.trend_follow_tickets.discard(ticket)
            else:
                self.logger.info(
                    f"REGIME EXIT: Keeping TF position #{ticket} ({order_type}), "
                    f"Loss={abs(profit_pips):.1f} pips > 10 pips threshold, letting SL handle it"
                )
        
        # Update previous states
        self.previous_regime = current_regime
        if trend_direction:
            self.previous_trend_direction = trend_direction
        self._save_all_state(current_regime, trend_direction)
        
        return positions_to_close
    
    # ========================================
    # TREND FOLLOWING SIGNALS
    # ========================================
    
    def get_trend_follow_signals(self, current_price, current_balance, market_data=None, ml_params=None, m30_data=None):
        """
        Generate trend following signals when regime is TRENDING or STRONG_TREND
        
        Entry Logic:
        1. Identify trend direction from ML params (BULLISH/BEARISH)
        2. Wait for pullback (RSI oversold in uptrend, overbought in downtrend)
        3. Enter in trend direction with tighter SL and wider TP
        
        current_price: current market price
        current_balance: current account balance
        market_data: DataFrame with M5 indicators (for RSI/EMA)
        ml_params: ML parameters dict (includes trend_direction, sl_pips, tp_pips)
        m30_data: DataFrame with MTF data (M30) for trend confirmation
        Returns: list of entry signal dicts
        """
        signals = []
        
        if not ml_params or not ml_params.get('use_trend_following', False):
            return signals
        
        # =====================================================================
        # INTELLIGENT DANGEROUS HOURS FILTER (Auto-Learned)
        # Learning Engine analyzes trade history and detects hours with high losses
        # This adapts automatically as market conditions change
        # =====================================================================
        from datetime import datetime
        import utils
        
        # Try to get dangerous hours from Learning Engine (auto-detected)
        adaptive_dangerous_hours = None
        dangerous_hours_source = "none"
        
        if get_adaptive_engine is not None:
            try:
                adaptive_engine = get_adaptive_engine()
                adaptive_params = adaptive_engine.get_adaptive_config()
                
                # Check if Learning Engine has detected dangerous hours
                if adaptive_params.get('DANGEROUS_HOURS_ENABLED', False):
                    learned_hours = adaptive_params.get('DANGEROUS_HOURS', [])
                    if learned_hours:
                        adaptive_dangerous_hours = learned_hours
                        dangerous_hours_source = "learned"
            except Exception:
                pass
        
        # Use learned hours if available, otherwise check config (which is empty by default)
        if adaptive_dangerous_hours:
            dangerous_hours = adaptive_dangerous_hours
            dangerous_hours_enabled = True
            self.logger.debug(f"Using LEARNED dangerous hours: {dangerous_hours}")
        else:
            # Config defaults - empty list means no hours blocked until learned
            dangerous_hours_enabled = getattr(config, 'DANGEROUS_HOURS_ENABLED', True)
            dangerous_hours = getattr(config, 'DANGEROUS_HOURS', [])
            if dangerous_hours:
                dangerous_hours_source = "config"
        
        buffer_minutes = getattr(config, 'DANGEROUS_HOURS_BUFFER_MINUTES', 15)
        
        if dangerous_hours_enabled and dangerous_hours:
            current_time = datetime.now()
            current_hour = current_time.hour
            current_minute = current_time.minute
            
            # Check if we're in a dangerous hour or within buffer
            is_dangerous = False
            matched_hour = None
            for dh in dangerous_hours:
                # Check if current hour matches
                if current_hour == dh:
                    is_dangerous = True
                    matched_hour = dh
                    break
                # Check if we're in buffer before dangerous hour
                if current_hour == dh - 1 and current_minute >= (60 - buffer_minutes):
                    is_dangerous = True
                    matched_hour = dh
                    break
                # Check if we're in buffer after dangerous hour
                if current_hour == (dh + 1) % 24 and current_minute < buffer_minutes:
                    is_dangerous = True
                    matched_hour = dh
                    break
            
            if is_dangerous:
                self.logger.warning(
                    f"TREND_FOLLOW: BLOCKED - Dangerous hour {current_hour}:{current_minute:02d} "
                    f"(hour {matched_hour} detected as high-risk via {dangerous_hours_source})"
                )
                return signals
        
        # Check if TF is paused due to consecutive losses
        if self.state_manager.is_tf_paused():
            pause_until = self.state_manager.get_tf_pause_until()
            self.logger.info(f"TREND_FOLLOW: Paused due to consecutive losses until {pause_until}")
            return signals
        
        # Get trend direction and parameters
        trend_direction = ml_params.get('trend_direction', 'BULLISH')
        sl_pips = ml_params.get('sl_pips', config.TREND_FOLLOW_SL_PIPS)
        tp_pips = ml_params.get('tp_pips', config.TREND_FOLLOW_TP_PIPS)
        max_positions = ml_params.get('max_positions', config.TREND_FOLLOW_MAX_POSITIONS)
        lot_size_multiplier = ml_params.get('lot_size_multiplier', 1.0)
        pullback_rsi_buy = ml_params.get('trend_pullback_rsi_buy', config.TREND_FOLLOW_PULLBACK_RSI_BUY)
        pullback_rsi_sell = ml_params.get('trend_pullback_rsi_sell', config.TREND_FOLLOW_PULLBACK_RSI_SELL)
        regime = ml_params.get('regime', 'TRENDING')
        
        # Check position limits - SEPARATE count for TF positions only
        pos_counts = self.get_position_counts_by_type()
        tf_positions = pos_counts['trend_follow']
        total_positions = pos_counts['total']
        
        # Check TF-specific limit
        if tf_positions >= max_positions:
            self.logger.info(
                f"TREND_FOLLOW: Max TF positions reached ({tf_positions}/{max_positions})"
            )
            return signals
        
        # Also check total limit for safety
        if total_positions >= config.MAX_CONCURRENT_POSITIONS:
            self.logger.info(
                f"TREND_FOLLOW: Max total positions reached ({total_positions}/{config.MAX_CONCURRENT_POSITIONS})"
            )
            return signals
        
        # =====================================================================
        # NEW FILTER 1: ADX MINIMUM THRESHOLD
        # Only enter TF trades when ADX confirms strong trend
        # =====================================================================
        adx_value = None
        adx_previous = None
        if market_data is not None and not market_data.empty:
            # Use adx_{period} column name format
            adx_col = f'adx_{config.FEATURE_ADX_PERIOD}'
            if adx_col in market_data.columns:
                adx_value = market_data[adx_col].iloc[-1]
                if len(market_data) >= 2:
                    adx_previous = market_data[adx_col].iloc[-2]
            elif 'adx' in market_data.columns:
                # Fallback to generic 'adx' column if exists
                adx_value = market_data['adx'].iloc[-1]
                if len(market_data) >= 2:
                    adx_previous = market_data['adx'].iloc[-2]
        
        # Use ML-adaptive ADX threshold if available, otherwise fall back to config
        adx_min = ml_params.get('tf_adx_min_threshold', getattr(config, 'TF_ADX_MIN_THRESHOLD', 25))
        adx_declining_skip = getattr(config, 'TF_ADX_DECLINING_SKIP', True)
        
        if adx_value is not None and not pd.isna(adx_value):
            if adx_value < adx_min:
                self.logger.debug(
                    f"TREND_FOLLOW: Skip - ADX {adx_value:.1f} < {adx_min} (trend not confirmed)"
                )
                return signals
            
            # Check if ADX is declining (trend weakening) - use 3-bar lookback
            if adx_declining_skip and adx_previous is not None:
                if adx_value < adx_previous - 0.5:  # ADX dropping (tighter: 0.5 instead of 1)
                    self.logger.debug(
                        f"TREND_FOLLOW: Skip - ADX declining ({adx_previous:.1f} -> {adx_value:.1f})"
                    )
                    return signals
            
            # NEW: Require ADX to be RISING for at least 2 bars to confirm trend momentum
            # This prevents entering during choppy/noise phases where ADX briefly spikes
            if market_data is not None and len(market_data) >= 4:
                adx_col = f'adx_{config.FEATURE_ADX_PERIOD}'
                if adx_col in market_data.columns:
                    adx_3bars_ago = market_data[adx_col].iloc[-3]
                    if not pd.isna(adx_3bars_ago) and adx_value < adx_3bars_ago:
                        self.logger.debug(
                            f"TREND_FOLLOW: Skip - ADX not rising over 3 bars "
                            f"({adx_3bars_ago:.1f} -> {adx_value:.1f})"
                        )
                        return signals
        
        # =====================================================================
        # NEW FILTER 2: CONSECUTIVE LOSS PROTECTION (TF-specific)
        # Pause TF after consecutive losses
        # =====================================================================
        try:
            from trade_history_logger import get_trade_logger
            trade_logger = get_trade_logger()
            
            max_consecutive = getattr(config, 'TF_MAX_CONSECUTIVE_LOSSES', 3)
            pause_minutes = getattr(config, 'TF_PAUSE_MINUTES', 30)
            
            # Check TF-specific losses (look at recent trades with TF_ comment)
            recent_trades = trade_logger.get_recent_trades(10)
            tf_consecutive_losses = 0
            last_tf_loss_time = None
            
            for trade in reversed(recent_trades):
                comment = trade.get('comment', '')
                if 'TF_' in comment:
                    if trade.get('outcome') == 'LOSS':
                        tf_consecutive_losses += 1
                        if not last_tf_loss_time:
                            last_tf_loss_time = trade.get('timestamp')
                    else:
                        break  # Found a TF win, stop counting
            
            if tf_consecutive_losses >= max_consecutive and last_tf_loss_time:
                from datetime import datetime
                try:
                    last_loss_dt = datetime.fromisoformat(last_tf_loss_time)
                    elapsed = (datetime.now() - last_loss_dt).total_seconds() / 60
                    remaining = pause_minutes - elapsed
                    
                    if remaining > 0:
                        self.logger.warning(
                            f"TREND_FOLLOW: PAUSED - {tf_consecutive_losses} consecutive TF losses, "
                            f"waiting {remaining:.1f} more minutes"
                        )
                        return signals
                except:
                    pass
        except Exception as e:
            self.logger.debug(f"TREND_FOLLOW: Could not check TF loss history: {e}")
        
        # =====================================================================
        # FILTER 3: SESSION-BASED LOT SIZE REDUCTION
        # Reduce risk in sessions with poor performance
        # =====================================================================
        import utils
        current_session = utils.get_current_session()
        session_name = current_session.get('name', 'UNKNOWN')
        
        session_lot_multiplier = 1.0
        if session_name == 'US':
            # US session is profitable (+$1,850) - no reduction needed
            session_lot_multiplier = getattr(config, 'TF_US_SESSION_LOT_MULTIPLIER', 1.0)
        elif session_name == 'EUROPE':
            # Europe session is losing (-$45) - reduce lot size
            session_lot_multiplier = getattr(config, 'TF_EUROPE_SESSION_LOT_MULTIPLIER', 0.7)
            self.logger.debug(f"TREND_FOLLOW: EUROPE session - lot size reduced to {session_lot_multiplier*100:.0f}%")
        elif session_name == 'EU-US OVERLAP':
            # EU-US Overlap is very profitable (+$1,584) - can increase slightly
            session_lot_multiplier = 1.1
        
        # Get RSI value for pullback detection
        rsi_value = None
        if market_data is not None and not market_data.empty:
            rsi_col = f'rsi_{config.FEATURE_RSI_PERIOD}'
            if rsi_col in market_data.columns:
                rsi_value = market_data[rsi_col].iloc[-1]
        
        if rsi_value is None or pd.isna(rsi_value):
            self.logger.warning("TREND_FOLLOW: RSI not available, cannot detect pullback")
            return signals
        
        # Get EMA for additional trend confirmation
        ema_col = f'ema_{config.TREND_FOLLOW_EMA_PERIOD}'
        ema_value = None
        if market_data is not None and ema_col in market_data.columns:
            ema_value = market_data[ema_col].iloc[-1]
        
        # Calculate lot size with multipliers (regime + session + risk_multiplier)
        risk_pct = self.risk_manager.get_current_risk_percentage(current_balance)
        base_volume = self.risk_manager.calculate_lot_size(current_balance, risk_pct, sl_pips)
        # Apply risk_multiplier from adaptive engine (reduces/increases lot based on P/L)
        adaptive_risk_mult = ml_params.get('risk_multiplier', 1.0) if ml_params else 1.0
        volume = round(base_volume * lot_size_multiplier * session_lot_multiplier * adaptive_risk_mult, 2)
        volume = max(volume, config.MIN_LOT_SIZE)  # Ensure minimum lot size
        
        # =====================================================================
        # CRITICAL FIX: MTF TREND DIRECTION CONFIRMATION
        # Prevent SELL in BULLISH M30 trend and BUY in BEARISH M30 trend
        # This was the #1 cause of losses: SELL trades in uptrend lost $-1,210
        # =====================================================================
        m30_trend_direction = None
        if m30_data is not None and not m30_data.empty:
            m30_trend_direction = self.get_mtf_trend_direction(m30_data)
        
        # =====================================================================
        # TREND CONFLICT COOLDOWN CHECK
        # If we recently had multiple conflicts, skip trying for a while
        # This prevents log spam and reduces CPU usage
        # =====================================================================
        if self._tf_conflict_cooldown_until is not None:
            if datetime.now() < self._tf_conflict_cooldown_until:
                # Still in cooldown - skip silently
                return signals
            else:
                # Cooldown expired - reset
                self._tf_conflict_cooldown_until = None
                self._tf_conflict_count = 0
                self._tf_conflict_logged = False

        
        # Get DI values to confirm trend strength
        plus_di = None
        minus_di = None
        if market_data is not None and not market_data.empty:
            plus_di_col = f'plus_di_{config.FEATURE_ADX_PERIOD}'
            minus_di_col = f'minus_di_{config.FEATURE_ADX_PERIOD}'
            if plus_di_col in market_data.columns:
                plus_di = market_data[plus_di_col].iloc[-1]
            if minus_di_col in market_data.columns:
                minus_di = market_data[minus_di_col].iloc[-1]
        
        # =====================================================================
        # NEW FILTER: DI DIRECTION MUST MATCH TREND DIRECTION
        # Prevents entering when ADX is high but DI doesn't confirm direction
        # This catches "choppy" ADX spikes that don't represent real trends
        # =====================================================================
        if plus_di is not None and minus_di is not None:
            di_diff = plus_di - minus_di  # Positive = BULLISH, Negative = BEARISH
            min_di_diff = getattr(config, 'REGIME_DI_DIFF_THRESHOLD', 10)
            
            if trend_direction == 'BULLISH' and di_diff < min_di_diff:
                self.logger.debug(
                    f"TREND_FOLLOW: Skip - DI doesn't confirm BULLISH "
                    f"(DI+={plus_di:.1f}, DI-={minus_di:.1f}, diff={di_diff:.1f} < {min_di_diff})"
                )
                return signals
            elif trend_direction == 'BEARISH' and (-di_diff) < min_di_diff:
                self.logger.debug(
                    f"TREND_FOLLOW: Skip - DI doesn't confirm BEARISH "
                    f"(DI+={plus_di:.1f}, DI-={minus_di:.1f}, diff={-di_diff:.1f} < {min_di_diff})"
                )
                return signals
        
        # =====================================================================
        # STRONG SIGNAL OVERRIDE CHECK
        # Allows TF entry even when MTF conflicts, if M1 shows very strong signals
        # =====================================================================
        strong_signal_override = False
        override_reason = None
        override_lot_multiplier = 1.0
        
        if getattr(config, 'TF_STRONG_SIGNAL_OVERRIDE', True):
            # Check ADX extreme (very strong trend)
            if adx_value is not None and adx_value >= getattr(config, 'TF_OVERRIDE_ADX_MIN', 45):
                strong_signal_override = True
                override_reason = f"ADX={adx_value:.1f} >= {config.TF_OVERRIDE_ADX_MIN}"
            
            # Check DI difference (clear directional dominance)
            if not strong_signal_override and plus_di is not None and minus_di is not None:
                di_diff = abs(plus_di - minus_di)
                if di_diff >= getattr(config, 'TF_OVERRIDE_DI_DIFF_MIN', 25):
                    # Verify DI matches trend direction
                    if (trend_direction == 'BULLISH' and plus_di > minus_di) or \
                       (trend_direction == 'BEARISH' and minus_di > plus_di):
                        strong_signal_override = True
                        override_reason = f"DI_DIFF={di_diff:.1f} >= {config.TF_OVERRIDE_DI_DIFF_MIN}"
            
            # Check RSI extreme
            if not strong_signal_override and rsi_value is not None:
                if trend_direction == 'BULLISH' and rsi_value <= getattr(config, 'TF_OVERRIDE_RSI_EXTREME_BUY', 25):
                    strong_signal_override = True
                    override_reason = f"RSI={rsi_value:.1f} <= {config.TF_OVERRIDE_RSI_EXTREME_BUY} (extreme oversold)"
                elif trend_direction == 'BEARISH' and rsi_value >= getattr(config, 'TF_OVERRIDE_RSI_EXTREME_SELL', 75):
                    strong_signal_override = True
                    override_reason = f"RSI={rsi_value:.1f} >= {config.TF_OVERRIDE_RSI_EXTREME_SELL} (extreme overbought)"
            
            # Check consecutive candles (breakout detection)
            if not strong_signal_override and market_data is not None and len(market_data) >= 6:
                consecutive_required = getattr(config, 'TF_OVERRIDE_CONSECUTIVE_CANDLES', 5)
                recent_candles = market_data.tail(consecutive_required)
                if trend_direction == 'BULLISH':
                    bullish_count = (recent_candles['close'] > recent_candles['open']).sum()
                    if bullish_count >= consecutive_required:
                        strong_signal_override = True
                        override_reason = f"{bullish_count} consecutive BULLISH candles"
                elif trend_direction == 'BEARISH':
                    bearish_count = (recent_candles['close'] < recent_candles['open']).sum()
                    if bearish_count >= consecutive_required:
                        strong_signal_override = True
                        override_reason = f"{bearish_count} consecutive BEARISH candles"
            
            # Apply lot reduction when overriding
            if strong_signal_override:
                override_lot_multiplier = getattr(config, 'TF_OVERRIDE_LOT_MULTIPLIER', 0.5)
        
        # BUY signal in BULLISH trend with pullback
        if trend_direction == 'BULLISH':
            # CRITICAL CHECK: Verify MTF confirms BULLISH (or at least not strongly BEARISH)
            if m30_trend_direction == 'BEARISH':
                # Check for strong signal override
                if strong_signal_override:
                    self.logger.warning(
                        f"TREND_FOLLOW: MTF CONFLICT OVERRIDDEN for BUY - {override_reason}"
                    )
                    # Apply reduced lot size for override trades
                    volume = round(volume * override_lot_multiplier, 2)
                    volume = max(volume, config.MIN_LOT_SIZE)
                else:
                    self._handle_tf_conflict("BUY", f"M5 BULLISH but {config.MTF_TIMEFRAME} BEARISH")
                    return signals
            
            # Reset conflict counter on success
            self._tf_conflict_count = 0
            
            # =====================================================================
            # TWO ENTRY MODES:
            # 1. PULLBACK ENTRY: RSI < pullback_rsi_buy (mild pullback in uptrend)
            # 2. MOMENTUM ENTRY: No pullback needed if ADX is very strong
            # =====================================================================
            is_pullback = rsi_value < pullback_rsi_buy
            
            # MOMENTUM ENTRY: When trend is very strong, allow entry without pullback
            momentum_entry_enabled = getattr(config, 'TREND_FOLLOW_MOMENTUM_ENTRY', True)
            momentum_adx_min = getattr(config, 'TREND_FOLLOW_MOMENTUM_ADX_MIN', 35)
            is_momentum_entry = False
            
            if momentum_entry_enabled and adx_value is not None:
                if adx_value >= momentum_adx_min:
                    is_momentum_entry = True
                    self.logger.info(
                        f"TREND_FOLLOW: MOMENTUM ENTRY enabled (ADX={adx_value:.1f} >= {momentum_adx_min})"
                    )
            
            # Additional confirmation: price near or above EMA
            price_above_ema = True
            if ema_value is not None and not pd.isna(ema_value):
                price_above_ema = current_price > ema_value - utils.pips_to_price(10)  # Allow 10 pips below EMA
            
            # Entry allowed if: (pullback OR momentum) AND price above EMA
            entry_allowed = (is_pullback or is_momentum_entry) and price_above_ema
            
            if entry_allowed:
                sl = current_price - utils.pips_to_price(sl_pips)
                
                # Pure Trailing Mode: No fixed TP (let trailing SL handle exit)
                pure_trailing = getattr(config, 'TF_PURE_TRAILING_ENABLED', False)
                if pure_trailing:
                    tp = None  # No TP - trailing SL will close the position
                else:
                    tp = current_price + utils.pips_to_price(tp_pips)
                
                regime_short = 'TR' if regime == 'TRENDING' else 'ST'
                entry_type = 'MOM' if is_momentum_entry and not is_pullback else 'PB'
                # Mark override trades with 'OV' suffix
                override_mark = ' OV' if strong_signal_override and m30_trend_direction == 'BEARISH' else ''
                
                signals.append({
                    'action': 'BUY',  # Market order, not limit
                    'price': current_price,
                    'volume': volume,
                    'sl': sl,
                    'tp': tp,
                    'comment': f"TF_BUY {entry_type} {regime_short}{override_mark}"
                })
                
                tp_info = 'PURE_TRAIL' if pure_trailing else f'{tp:.2f}' if tp is not None else 'None'
                sl_info = f"{sl:.2f}" if sl is not None else "None"
                self.logger.info(
                    f"TREND_FOLLOW BUY ({entry_type}{override_mark}): Price={current_price:.2f}, RSI={rsi_value:.1f}, ADX={adx_value if adx_value else 0:.1f}, "
                    f"SL={sl_info}, TP={tp_info}, Vol={volume}, Regime={regime}"
                )
        
        # SELL signal in BEARISH trend with pullback
        elif trend_direction == 'BEARISH':
            # =====================================================================
            # CRITICAL FIX: NEVER SELL when price is clearly in uptrend
            # This caused $-1,941 loss in TRENDING regime
            # EXCEPTION: Allow if strong signal override is active
            # =====================================================================
            
            mtf_conflict = False
            
            # Block SELL if MTF trend is BULLISH (strong uptrend on higher timeframe)
            if m30_trend_direction == 'BULLISH':
                mtf_conflict = True
                conflict_reason = f"M5 BEARISH but {config.MTF_TIMEFRAME} BULLISH"
            
            # Block SELL if DI+ is significantly stronger than DI- (buyers dominating)
            if not mtf_conflict and plus_di is not None and minus_di is not None:
                di_diff = plus_di - minus_di
                if di_diff > 15:  # DI+ is 15 points stronger than DI-
                    mtf_conflict = True
                    conflict_reason = f"DI+ ({plus_di:.1f}) >> DI- ({minus_di:.1f})"
            
            # Handle conflict (with possible override)
            if mtf_conflict:
                if strong_signal_override:
                    self.logger.warning(
                        f"TREND_FOLLOW: MTF CONFLICT OVERRIDDEN for SELL - {override_reason}"
                    )
                    # Apply reduced lot size for override trades
                    volume = round(volume * override_lot_multiplier, 2)
                    volume = max(volume, config.MIN_LOT_SIZE)
                else:
                    self._handle_tf_conflict("SELL", conflict_reason)
                    return signals
            
            # Reset conflict counter on success path
            self._tf_conflict_count = 0
            
            # =====================================================================
            # TWO ENTRY MODES:
            # 1. PULLBACK ENTRY: RSI > pullback_rsi_sell (mild bounce in downtrend)
            # 2. MOMENTUM ENTRY: No pullback needed if ADX is very strong
            # =====================================================================
            is_pullback = rsi_value > pullback_rsi_sell
            
            # MOMENTUM ENTRY: When trend is very strong, allow entry without pullback
            momentum_entry_enabled = getattr(config, 'TREND_FOLLOW_MOMENTUM_ENTRY', True)
            momentum_adx_min = getattr(config, 'TREND_FOLLOW_MOMENTUM_ADX_MIN', 35)
            is_momentum_entry = False
            
            if momentum_entry_enabled and adx_value is not None:
                if adx_value >= momentum_adx_min:
                    is_momentum_entry = True
                    self.logger.info(
                        f"TREND_FOLLOW: MOMENTUM ENTRY enabled (ADX={adx_value:.1f} >= {momentum_adx_min})"
                    )
            
            # Additional confirmation: price near or below EMA
            price_below_ema = True
            if ema_value is not None and not pd.isna(ema_value):
                price_below_ema = current_price < ema_value + utils.pips_to_price(10)  # Allow 10 pips above EMA
            
            # Entry allowed if: (pullback OR momentum) AND price below EMA
            entry_allowed = (is_pullback or is_momentum_entry) and price_below_ema
            
            if entry_allowed:
                sl = current_price + utils.pips_to_price(sl_pips)
                
                # Pure Trailing Mode: No fixed TP (let trailing SL handle exit)
                pure_trailing = getattr(config, 'TF_PURE_TRAILING_ENABLED', False)
                if pure_trailing:
                    tp = None  # No TP - trailing SL will close the position
                else:
                    tp = current_price - utils.pips_to_price(tp_pips)
                
                regime_short = 'TR' if regime == 'TRENDING' else 'ST'
                entry_type = 'MOM' if is_momentum_entry and not is_pullback else 'PB'
                # Mark override trades with 'OV' suffix
                override_mark = ' OV' if strong_signal_override and mtf_conflict else ''
                
                signals.append({
                    'action': 'SELL',  # Market order, not limit
                    'price': current_price,
                    'volume': volume,
                    'sl': sl,
                    'tp': tp,
                    'comment': f"TF_SEL {entry_type} {regime_short}{override_mark}"
                })
                
                tp_info = 'PURE_TRAIL' if pure_trailing else f'{tp:.2f}' if tp is not None else 'None'
                sl_info = f"{sl:.2f}" if sl is not None else "None"
                self.logger.info(
                    f"TREND_FOLLOW SELL ({entry_type}{override_mark}): Price={current_price:.2f}, RSI={rsi_value:.1f}, ADX={adx_value if adx_value else 0:.1f}, "
                    f"SL={sl_info}, TP={tp_info}, Vol={volume}, Regime={regime}"
                )
        
        # Log if no signal due to no pullback
        if not signals:
            self.logger.debug(
                f"TREND_FOLLOW: No signal - Trend={trend_direction}, RSI={rsi_value:.1f}, "
                f"Need {'<'+str(pullback_rsi_buy) if trend_direction == 'BULLISH' else '>'+str(pullback_rsi_sell)} for pullback"
            )
        
        return signals
    
    # ========================================
    # ENTRY SIGNALS
    # ========================================

    
    def get_entry_signals(self, current_price, current_balance, market_data=None, ml_params=None, m30_data=None):
        """
        Generate entry signals with enhanced filters and regime-aware logic
        
        Features:
        1. Pause grid when STRONG_TREND or PENDING_BREAKOUT
        2. RSI entry filter (BUY when RSI < 35, SELL when RSI > 65)
        3. Z-Score entry filter (|Z| > 1.5)
        4. Trend-following mode (TRENDING regime only trades with trend)
        5. Respect counter_trend_allowed flag
        6. MTF Confluence filter (M30 EMA trend direction)
        
        current_price: current market price
        current_balance: current account balance
        market_data: DataFrame with M5 indicators (for filters)
        ml_params: ML parameters dict (includes should_pause, counter_trend_allowed, etc.)
        m30_data: DataFrame with MTF data (M30) for MTF filter (optional)
        Returns: list of entry signal dicts
        """
        signals = []
        
        # ========================================
        # LOAD ADAPTIVE PARAMETERS FROM LEARNING ENGINE
        # All trading decisions are now data-driven
        # ========================================
        adaptive_params = {}
        if get_adaptive_engine is not None:
            try:
                adaptive_engine = get_adaptive_engine()
                adaptive_params = adaptive_engine.get_adaptive_config()
            except Exception as e:
                self.logger.debug(f"Could not load adaptive params: {e}")
        
        # Helper function to get adaptive or config value
        def get_adaptive(name, config_default):
            return adaptive_params.get(name, getattr(config, name, config_default))
        
        # ========================================
        # GRID TRADING RESTRICTIONS (Data-Driven from Learning Engine)
        # ========================================
        # Check if Grid trading is enabled globally (adaptive)
        grid_enabled = get_adaptive('GRID_ENABLED', True)
        if not grid_enabled:
            self.logger.debug("Grid trading disabled by Adaptive Engine")
            return signals
        
        # Get current regime
        regime = ml_params.get('regime', 'SIDEWAYS') if ml_params else 'SIDEWAYS'
        
        # PENDING_BREAKOUT: Check if trading should be disabled (adaptive)
        pending_breakout_enabled = get_adaptive('PENDING_BREAKOUT_TRADE_ENABLED', True)
        if regime == 'PENDING_BREAKOUT' and not pending_breakout_enabled:
            if not self._grid_paused_logged:
                self.logger.warning(f"Grid PAUSED: PENDING_BREAKOUT disabled by Adaptive Engine")
                self._grid_paused_logged = True
            return signals
        
        # SIDEWAYS: Check if Grid in SIDEWAYS is enabled (adaptive)
        sideways_enabled = get_adaptive('GRID_SIDEWAYS_ENABLED', True)
        if regime == 'SIDEWAYS' and not sideways_enabled:
            self.logger.debug("Grid skipped: SIDEWAYS disabled by Adaptive Engine")
            return signals
        
        # MILD_TREND: Check if Grid trading is enabled in MILD_TREND (adaptive)
        mild_trend_enabled = get_adaptive('GRID_MILD_TREND_ENABLED', True)
        if regime == 'MILD_TREND' and not mild_trend_enabled:
            self.logger.debug("Grid skipped: MILD_TREND disabled by Adaptive Engine")
            return signals
        
        # CRITICAL: Check if grid should be paused
        if ml_params and ml_params.get('should_pause', False):
            regime = ml_params.get('regime', 'UNKNOWN')
            # Only log once to avoid spam
            if not self._grid_paused_logged:
                self.logger.warning(
                    f"Grid PAUSED due to {regime}. Waiting for breakout direction..."
                )
                self._grid_paused_logged = True
            return signals  # Return empty list
        else:
            # Grid is not paused - reset the flag
            if self._grid_paused_logged:
                self.logger.info("Grid RESUMED - PENDING_BREAKOUT ended.")
                self._grid_paused_logged = False
        
        # MILD_TREND CONSECUTIVE LOSS PROTECTION
        # Check if we should pause MILD_TREND due to consecutive losses
        regime = ml_params.get('regime', 'SIDEWAYS') if ml_params else 'SIDEWAYS'
        if regime == 'MILD_TREND':
            try:
                from trade_history_logger import get_trade_logger
                trade_logger = get_trade_logger()
                max_losses = getattr(config, 'MILD_TREND_MAX_CONSECUTIVE_LOSSES', 3)
                pause_mins = getattr(config, 'MILD_TREND_PAUSE_MINUTES', 20)
                
                should_pause, remaining_mins, consec_losses = trade_logger.should_pause_regime(
                    'MILD_TREND', max_losses, pause_mins
                )
                
                if should_pause:
                    self.logger.warning(
                        f"MILD_TREND PAUSED: {consec_losses} consecutive losses. "
                        f"Resuming in {remaining_mins:.1f} minutes."
                    )
                    return signals  # Return empty list
                elif consec_losses >= 2:
                    self.logger.info(
                        f"MILD_TREND WARNING: {consec_losses} consecutive losses. "
                        f"Pause at {max_losses} losses."
                    )
            except Exception as e:
                self.logger.debug(f"Could not check MILD_TREND pause: {e}")
        
        # GRID CONSECUTIVE LOSS PROTECTION (mirrors TF protection)
        if regime in ('SIDEWAYS', 'MILD_TREND', 'PENDING_BREAKOUT'):
            try:
                from trade_history_logger import get_trade_logger
                trade_logger = get_trade_logger()
                max_grid_losses = getattr(config, 'GRID_MAX_CONSECUTIVE_LOSSES', 3)
                grid_pause_mins = getattr(config, 'GRID_PAUSE_MINUTES', 30)
                
                should_pause, remaining_mins, consec_losses = trade_logger.should_pause_regime(
                    'GRID', max_grid_losses, grid_pause_mins
                )
                
                if should_pause:
                    self.logger.warning(
                        f"GRID PAUSED: {consec_losses} consecutive grid losses. "
                        f"Resuming in {remaining_mins:.1f} minutes."
                    )
                    return signals
            except Exception as e:
                self.logger.debug(f"Could not check GRID pause: {e}")
        
        # DAILY LOSS LIMIT (circuit breaker)
        if getattr(config, 'DAILY_LOSS_LIMIT_ENABLED', False):
            try:
                daily_limit_pct = getattr(config, 'DAILY_LOSS_LIMIT_PERCENT', 3.0)
                # Estimate daily P/L from trade logger
                from trade_history_logger import get_trade_logger
                trade_logger = get_trade_logger()
                daily_pnl = trade_logger.get_daily_pnl()
                daily_loss_pct = abs(daily_pnl) / current_balance * 100 if daily_pnl < 0 else 0
                
                if daily_loss_pct >= daily_limit_pct:
                    self.logger.warning(
                        f"DAILY LOSS LIMIT: Today's loss ${daily_pnl:.0f} ({daily_loss_pct:.1f}%) "
                        f">= limit {daily_limit_pct}%. All trading PAUSED until tomorrow."
                    )
                    return signals
            except Exception as e:
                self.logger.debug(f"Could not check daily loss limit: {e}")
        
        # TREND FOLLOWING MODE: Switch to trend following when regime is TRENDING/STRONG_TREND
        if ml_params and ml_params.get('use_trend_following', False):
            self.logger.info(
                f"MODE: TREND FOLLOWING (Regime={ml_params.get('regime')}, "
                f"Direction={ml_params.get('trend_direction')})"
            )
            return self.get_trend_follow_signals(
                current_price, current_balance, market_data, ml_params, m30_data
            )
        
        # GRID TRADING MODE: Continue with grid logic
        self.logger.debug(f"MODE: GRID TRADING (Regime={ml_params.get('regime', 'SIDEWAYS') if ml_params else 'SIDEWAYS'})")
        
        # =====================================================================
        # DANGEROUS HOURS FILTER FOR GRID (mirrors TF filter)
        # Grid trades during dangerous hours (e.g. low-liquidity ASIA hours)
        # had 100% loss rate in March 2026 — block them.
        # =====================================================================
        from datetime import datetime as _dt
        _dh_hours = None
        _dh_source = "none"
        if get_adaptive_engine is not None:
            try:
                _ae = get_adaptive_engine()
                _ap = _ae.get_adaptive_config()
                if _ap.get('DANGEROUS_HOURS_ENABLED', False):
                    _learned = _ap.get('DANGEROUS_HOURS', [])
                    if _learned:
                        _dh_hours = _learned
                        _dh_source = "learned"
            except Exception:
                pass
        if not _dh_hours:
            _dh_enabled = getattr(config, 'DANGEROUS_HOURS_ENABLED', True)
            _dh_hours = getattr(config, 'DANGEROUS_HOURS', [])
            if _dh_hours:
                _dh_source = "config"
            else:
                _dh_enabled = False
        else:
            _dh_enabled = True

        if _dh_enabled and _dh_hours:
            _now = _dt.now()
            _cur_h = _now.hour
            _cur_m = _now.minute
            _buf = getattr(config, 'DANGEROUS_HOURS_BUFFER_MINUTES', 15)
            _is_dangerous = False
            _matched_h = None
            for _dh in _dh_hours:
                if _cur_h == _dh:
                    _is_dangerous = True
                    _matched_h = _dh
                    break
                if _cur_h == _dh - 1 and _cur_m >= (60 - _buf):
                    _is_dangerous = True
                    _matched_h = _dh
                    break
                if _cur_h == (_dh + 1) % 24 and _cur_m < _buf:
                    _is_dangerous = True
                    _matched_h = _dh
                    break
            if _is_dangerous:
                self.logger.warning(
                    f"GRID: BLOCKED - Dangerous hour {_cur_h}:{_cur_m:02d} "
                    f"(hour {_matched_h} detected as high-risk via {_dh_source})"
                )
                return signals
        
        # Ensure grid levels exist
        if not self.grid_levels['BUY'] and not self.grid_levels['SELL']:
            self.logger.warning("No grid levels calculated")
            return signals
        
        # Check position limits - SEPARATE count for Grid positions only
        pos_counts = self.get_position_counts_by_type()
        grid_positions = pos_counts['grid']
        total_positions = pos_counts['total']
        
        # Use adaptive max positions from Learning Engine, fallback to ml_params/config
        max_grid_positions = get_adaptive('MAX_GRID_POSITIONS', 
            ml_params.get('max_positions', config.MAX_GRID_POSITIONS) if ml_params else config.MAX_GRID_POSITIONS
        )
        
        # Check Grid-specific limit
        if grid_positions >= max_grid_positions:
            self.logger.info(
                f"GRID: Max Grid positions reached ({grid_positions}/{max_grid_positions}) "
                f"for regime {ml_params.get('regime', 'N/A') if ml_params else 'N/A'}"
            )
            return signals
        
        # Also check total limit for safety
        if total_positions >= config.MAX_CONCURRENT_POSITIONS:
            self.logger.info(
                f"GRID: Max total positions reached ({total_positions}/{config.MAX_CONCURRENT_POSITIONS})"
            )
            return signals
        
        # =====================================================================
        # BUG FIX: Limit pending orders to REMAINING grid slots
        # OLD: max_new_orders = MAX_PENDING_ORDERS - current_pending (could be 4!)
        #   -> 4 pendings placed, price sweeps through -> 4 positions open at once!
        #   -> Violates MAX_GRID_POSITIONS=1, causes cascading losses
        # NEW: max_new_orders = min(pending_limit, remaining_grid_slots)
        #   -> If MAX_GRID_POSITIONS=1 and 0 grid positions, only 1 pending allowed
        #   -> If MAX_GRID_POSITIONS=1 and 1 grid position, NO new pending
        # =====================================================================
        current_pending_count = len(self.pending_orders)
        pending_limit = config.MAX_PENDING_ORDERS - current_pending_count
        remaining_grid_slots = max_grid_positions - grid_positions
        
        # Count existing Grid pending orders (exclude TF orders from count)
        grid_pending_count = sum(
            1 for o in self.pending_orders 
            if 'TF' not in o.get('comment', '') and o.get('type', '') in ('BUY_LIMIT', 'SELL_LIMIT')
        )
        remaining_grid_slots_with_pending = max_grid_positions - grid_positions - grid_pending_count
        
        max_new_orders = max(0, min(pending_limit, remaining_grid_slots_with_pending))
        
        if max_new_orders <= 0:
            if pending_limit <= 0:
                self.logger.debug(f"Max pending orders reached ({config.MAX_PENDING_ORDERS})")
            else:
                self.logger.debug(
                    f"Grid slot limit: {grid_positions} positions + {grid_pending_count} pending "
                    f">= {max_grid_positions} max. No new orders."
                )
            return signals
        
        # Get regime-specific flags
        counter_trend_allowed = ml_params.get('counter_trend_allowed', True) if ml_params else True
        trend_direction = ml_params.get('trend_direction', 'BULLISH') if ml_params else 'BULLISH'
        regime = ml_params.get('regime', 'SIDEWAYS') if ml_params else 'SIDEWAYS'
        
        # MILD_TREND: Trend direction bias - prefer trades with trend direction
        # If enabled, counter-trend trades have 50% reduced chance (skip every other one)
        trend_direction_bias = ml_params.get('trend_direction_bias', False) if ml_params else False
        
        # ADAPTIVE FILTER SETTINGS from ML
        rsi_filter_enabled = ml_params.get('rsi_filter_enabled', config.RSI_FILTER_ENABLED) if ml_params else config.RSI_FILTER_ENABLED
        zscore_filter_enabled = ml_params.get('zscore_filter_enabled', config.ZSCORE_FILTER_ENABLED) if ml_params else config.ZSCORE_FILTER_ENABLED
        mtf_filter_enabled = ml_params.get('mtf_filter_enabled', config.MTF_FILTER_ENABLED) if ml_params else config.MTF_FILTER_ENABLED
        mtf_strict_mode = ml_params.get('mtf_strict_mode', config.MTF_STRICT_MODE) if ml_params else config.MTF_STRICT_MODE
        
        # Get current risk percentage
        risk_pct = self.risk_manager.get_current_risk_percentage(current_balance)
        
        # Dynamic SL based on session (from calculate_grid_levels)
        sl_pips = self.current_sl
        
        # Calculate lot size with dynamic SL
        volume = self.risk_manager.calculate_lot_size(current_balance, risk_pct, sl_pips)
        # Apply risk_multiplier from adaptive engine
        adaptive_risk_mult = ml_params.get('risk_multiplier', 1.0) if ml_params else 1.0
        volume = round(volume * adaptive_risk_mult, 2)
        volume = max(volume, config.MIN_LOT_SIZE)
        
        # Calculate maximum distance for orders (increased for more grid coverage)
        max_order_distance_pips = self.current_grid_step * 5  # Increased from 2 to 5 for wider grid coverage
        max_distance = utils.pips_to_price(max_order_distance_pips)
        
        # Get entry filters from market_data
        rsi_filter_active = False
        zscore_filter_active = False
        rsi_value = None
        zscore_value = None
        
        if market_data is not None and not market_data.empty:
            # RSI filter
            rsi_col = f'rsi_{config.FEATURE_RSI_PERIOD}'
            if rsi_col in market_data.columns:
                rsi_value = market_data[rsi_col].iloc[-1]
                rsi_filter_active = not pd.isna(rsi_value)
            
            # Z-Score filter
            zscore_col = f'zscore_{config.ZSCORE_PERIOD}'
            if zscore_col in market_data.columns:
                zscore_value = market_data[zscore_col].iloc[-1]
                zscore_filter_active = not pd.isna(zscore_value)
        
        # GET ADAPTIVE THRESHOLDS from ML params
        adaptive_zscore = ml_params.get('adaptive_zscore_threshold', config.ZSCORE_ENTRY_MIN) if ml_params else config.ZSCORE_ENTRY_MIN
        adaptive_rsi_oversold = ml_params.get('adaptive_rsi_oversold', config.RSI_OVERSOLD) if ml_params else config.RSI_OVERSOLD
        adaptive_rsi_overbought = ml_params.get('adaptive_rsi_overbought', config.RSI_OVERBOUGHT) if ml_params else config.RSI_OVERBOUGHT
        session_name = ml_params.get('session_name', 'UNKNOWN') if ml_params else 'UNKNOWN'
        
        # LOG FILTER STATUS for debugging (with adaptive thresholds)
        filter_status = []
        if rsi_filter_active:
            rsi_status = "OVERSOLD" if rsi_value < adaptive_rsi_oversold else ("OVERBOUGHT" if rsi_value > adaptive_rsi_overbought else "NEUTRAL")
            filter_status.append(f"RSI={rsi_value:.1f} ({rsi_status}, BUY<{adaptive_rsi_oversold}, SELL>{adaptive_rsi_overbought})")
        else:
            filter_status.append("RSI=N/A")
            
        if zscore_filter_active:
            zscore_status = "BUY_ZONE" if zscore_value < -adaptive_zscore else ("SELL_ZONE" if zscore_value > adaptive_zscore else "NEUTRAL")
            filter_status.append(f"Z={zscore_value:.2f} ({zscore_status}, BUY<-{adaptive_zscore:.2f}, SELL>{adaptive_zscore:.2f})")
        else:
            filter_status.append("Z=N/A")
        
        self.logger.info(f"Filter Status: {' | '.join(filter_status)} | {config.MTF_TIMEFRAME}={self.get_mtf_trend_direction(m30_data)} | Regime={regime} | Session={session_name}")
        
        # Collect candidate signals
        candidates = []
        
        # Get MTF trend direction for MTF filter
        m30_trend = self.get_mtf_trend_direction(m30_data)
        
        
        # BUY candidates (below current price)
        for buy_level in self.grid_levels['BUY']:
            # Skip if level already has pending order
            if self._level_has_pending_order(buy_level, 'BUY_LIMIT'):
                continue
            
            # Skip if level is above current price (invalid for BUY_LIMIT)
            if buy_level >= current_price:
                continue
            
            # Calculate distance from current price
            distance = abs(current_price - buy_level)
            
            # Skip if too far
            if distance > max_distance:
                continue
            
            # TREND-FOLLOWING LOGIC: Skip BUY if not allowed
            if not counter_trend_allowed and trend_direction == 'BEARISH':
                self.logger.debug(
                    f"BUY signal skipped: TRENDING regime, direction={trend_direction}"
                )
                continue
            
            # MILD_TREND BIAS: Reduce counter-trend trades by 70%
            # In BEARISH trend, BUY is counter-trend - skip 70% of them (increased from 50%)
            if trend_direction_bias and trend_direction == 'BEARISH':
                import random
                if random.random() < 0.7:  # 70% chance to skip (was 50%)
                    self.logger.debug(
                        f"BUY signal reduced: MILD_TREND bias, trend={trend_direction} (70% filter)"
                    )
                    continue
            
            # MTF CONFLUENCE FILTER: Adaptive - enabled only for TRENDING regime
            if mtf_filter_enabled:
                mtf_allowed, mtf_reason = self.check_mtf_confluence('BUY_LIMIT', m30_data, mtf_strict_mode)
                if not mtf_allowed:
                    self.logger.debug(f"BUY signal filtered by MTF (adaptive): {mtf_reason}")
                    continue
            
            # RSI FILTER: Adaptive - uses dynamic thresholds based on session/regime/volatility
            if rsi_filter_enabled and rsi_filter_active and regime in ['SIDEWAYS', 'MILD_TREND']:
                if rsi_value >= adaptive_rsi_oversold:
                    self.logger.debug(
                        f"BUY signal filtered: RSI={rsi_value:.1f} not oversold "
                        f"(need < {adaptive_rsi_oversold}) [Adaptive: {session_name}]"
                    )
                    continue
            
            # Z-SCORE FILTER: Adaptive - uses dynamic thresholds based on session/regime/volatility
            if zscore_filter_enabled and zscore_filter_active and regime in ['SIDEWAYS', 'MILD_TREND']:
                if zscore_value > -adaptive_zscore:
                    self.logger.debug(
                        f"BUY signal filtered: Z-Score={zscore_value:.2f} not low enough "
                        f"(need < -{adaptive_zscore:.2f}) [Adaptive: {session_name}]"
                    )
                    continue
            
            # Signal PASSED all filters
            # Shorten regime name for comment (max 31 chars for MT5)
            regime_short = {'SIDEWAYS': 'SW', 'MILD_TREND': 'MT', 'TRENDING': 'TR', 'STRONG_TREND': 'ST'}.get(regime, regime[:2])
            
            # CRITICAL FIX: Calculate SL/TP and validate BEFORE adding candidate
            # Use MAX(buy_level, current_price) as reference to prevent SL on wrong side
            # When near-fill triggers, execution happens at current_price, not buy_level
            effective_entry = max(buy_level, current_price)  # Worst case for BUY SL
            candidate_sl = effective_entry - utils.pips_to_price(sl_pips)
            candidate_tp = buy_level + utils.pips_to_price(self.current_tp)
            
            # Ensure SL is always below the entry price with minimum buffer (10 pips)
            min_sl_buffer = utils.pips_to_price(10)
            if candidate_sl >= buy_level - min_sl_buffer:
                candidate_sl = buy_level - utils.pips_to_price(max(sl_pips, 20))
            
            candidates.append({
                'action': 'BUY_LIMIT',
                'price': buy_level,
                'volume': volume,
                'sl': candidate_sl,
                'tp': candidate_tp,
                'comment': f"GBuy {buy_level:.2f} {regime_short}",
                'distance': distance,
                'rsi': rsi_value if rsi_filter_active else None,
                'zscore': zscore_value if zscore_filter_active else None
            })
        
        # SELL candidates (above current price)
        for sell_level in self.grid_levels['SELL']:
            # ========================================
            # SELL DISABLED CHECK (Adaptive from Learning Engine)
            # ========================================
            sell_disabled = get_adaptive('GRID_SELL_DISABLED', False)
            if sell_disabled:
                self.logger.debug("SELL Grid disabled by Adaptive Engine (SELL losing money)")
                break  # Exit the SELL loop entirely
            
            # Skip if level already has pending order
            if self._level_has_pending_order(sell_level, 'SELL_LIMIT'):
                continue
            
            # Skip if level is below current price (invalid for SELL_LIMIT)
            if sell_level <= current_price:
                continue
            
            # Calculate distance from current price
            distance = abs(sell_level - current_price)
            
            # Skip if too far
            if distance > max_distance:
                continue
            
            # TREND-FOLLOWING LOGIC: Skip SELL if not allowed
            if not counter_trend_allowed and trend_direction == 'BULLISH':
                self.logger.debug(
                    f"SELL signal skipped: TRENDING regime, direction={trend_direction}"
                )
                continue
            
            # MILD_TREND BIAS: Reduce counter-trend trades by 70%
            # In BULLISH trend, SELL is counter-trend - skip 70% of them (increased from 50%)
            if trend_direction_bias and trend_direction == 'BULLISH':
                import random
                if random.random() < 0.7:  # 70% chance to skip (was 50%)
                    self.logger.debug(
                        f"SELL signal reduced: MILD_TREND bias, trend={trend_direction} (70% filter)"
                    )
                    continue
            
            # MTF CONFLUENCE FILTER: Adaptive - enabled only for TRENDING regime
            if mtf_filter_enabled:
                mtf_allowed, mtf_reason = self.check_mtf_confluence('SELL_LIMIT', m30_data, mtf_strict_mode)
                if not mtf_allowed:
                    self.logger.debug(f"SELL signal filtered by MTF (adaptive): {mtf_reason}")
                    continue
            
            # RSI FILTER: Adaptive - uses dynamic thresholds based on session/regime/volatility
            if rsi_filter_enabled and rsi_filter_active and regime in ['SIDEWAYS', 'MILD_TREND']:
                if rsi_value <= adaptive_rsi_overbought:
                    self.logger.debug(
                        f"SELL signal filtered: RSI={rsi_value:.1f} not overbought "
                        f"(need > {adaptive_rsi_overbought}) [Adaptive: {session_name}]"
                    )
                    continue
            
            # Z-SCORE FILTER: Adaptive - uses dynamic thresholds based on session/regime/volatility
            if zscore_filter_enabled and zscore_filter_active and regime in ['SIDEWAYS', 'MILD_TREND']:
                if zscore_value < adaptive_zscore:
                    self.logger.debug(
                        f"SELL signal filtered: Z-Score={zscore_value:.2f} not high enough "
                        f"(need > {adaptive_zscore:.2f}) [Adaptive: {session_name}]"
                    )
                    continue
            
            # Signal PASSED all filters
            # Shorten regime name for comment (max 31 chars for MT5)
            regime_short = {'SIDEWAYS': 'SW', 'MILD_TREND': 'MT', 'TRENDING': 'TR', 'STRONG_TREND': 'ST'}.get(regime, regime[:2])
            
            # CRITICAL FIX: Calculate SL/TP and validate BEFORE adding candidate
            # Use MIN(sell_level, current_price) as reference to prevent SL on wrong side
            effective_entry = min(sell_level, current_price)  # Worst case for SELL SL
            candidate_sl = effective_entry + utils.pips_to_price(sl_pips)
            candidate_tp = sell_level - utils.pips_to_price(self.current_tp)
            
            # Ensure SL is always above the entry price with minimum buffer (10 pips)
            min_sl_buffer = utils.pips_to_price(10)
            if candidate_sl <= sell_level + min_sl_buffer:
                candidate_sl = sell_level + utils.pips_to_price(max(sl_pips, 20))
            
            candidates.append({
                'action': 'SELL_LIMIT',
                'price': sell_level,
                'volume': volume,
                'sl': candidate_sl,
                'tp': candidate_tp,
                'comment': f"GSel {sell_level:.2f} {regime_short}",
                'distance': distance,
                'rsi': rsi_value if rsi_filter_active else None,
                'zscore': zscore_value if zscore_filter_active else None
            })
        
        # Sort candidates by distance (closest first)
        candidates.sort(key=lambda x: x['distance'])
        
        # Take only up to max_new_orders closest levels
        for candidate in candidates[:max_new_orders]:
            # CRITICAL: Validate TP direction before adding signal
            # This prevents TP hits with negative profit due to wrong TP direction
            action = candidate['action']
            entry_price = candidate['price']
            tp_price = candidate['tp']
            sl_price = candidate['sl']
            
            is_valid = True
            if 'BUY' in action:
                # BUY orders: TP must be ABOVE entry, SL must be BELOW entry
                if tp_price is not None and tp_price <= entry_price:
                    self.logger.error(
                        f"INVALID TP: {action} @ {entry_price:.2f} has TP={tp_price:.2f} (TP must be > entry). SKIPPING!"
                    )
                    is_valid = False
                if sl_price >= entry_price:
                    self.logger.error(
                        f"INVALID SL: {action} @ {entry_price:.2f} has SL={sl_price:.2f} (SL must be < entry). SKIPPING!"
                    )
                    is_valid = False
            elif 'SELL' in action:
                # SELL orders: TP must be BELOW entry, SL must be ABOVE entry
                if tp_price is not None and tp_price >= entry_price:
                    self.logger.error(
                        f"INVALID TP: {action} @ {entry_price:.2f} has TP={tp_price:.2f} (TP must be < entry). SKIPPING!"
                    )
                    is_valid = False
                if sl_price <= entry_price:
                    self.logger.error(
                        f"INVALID SL: {action} @ {entry_price:.2f} has SL={sl_price:.2f} (SL must be > entry). SKIPPING!"
                    )
                    is_valid = False
            
            if not is_valid:
                continue  # Skip this invalid signal
            
            # Clean up before returning
            rsi_info = candidate.pop('rsi')
            zscore_info = candidate.pop('zscore')
            candidate.pop('distance')
            signals.append(candidate)
            
            # Log signal with filter info
            filter_info = []
            if rsi_info is not None:
                filter_info.append(f"RSI={rsi_info:.1f}")
            if zscore_info is not None:
                filter_info.append(f"Z={zscore_info:.2f}")
            
            self.logger.info(
                f"Signal generated: {candidate['action']} @ {candidate['price']:.2f} "
                f"[{', '.join(filter_info) if filter_info else 'No filters'}]"
            )
        
        if signals:
            self.logger.info(
                f"Generated {len(signals)}/{len(candidates)} entry signals "
                f"(pending: {current_pending_count}/{config.MAX_PENDING_ORDERS}, "
                f"regime: {regime})"
            )
        elif candidates:
            self.logger.info(
                f"All {len(candidates)} candidates filtered out "
                f"(RSI/Z-Score conditions not met)"
            )
        
        return signals
    
    def _level_has_pending_order(self, price, order_type, tolerance_pips=5):
        """
        Check if a pending order exists at this grid level
        
        price: grid level price
        order_type: 'BUY_LIMIT' or 'SELL_LIMIT'
        tolerance_pips: price tolerance
        Returns: True if pending order exists
        """
        tolerance = utils.pips_to_price(tolerance_pips)
        
        for order in self.pending_orders:
            if order['type'] == order_type:
                if abs(order['price'] - price) <= tolerance:
                    return True
        
        return False
    
    def clear_pending_orders(self):
        """
        Cancel all pending orders (used when recalculating grid)
        """
        num_orders = len(self.pending_orders)
        if num_orders > 0:
            self.pending_orders.clear()
            self.logger.info(f"Cleared {num_orders} pending orders")
    
    def cancel_stale_pending_orders(self, current_price, max_age_hours=1, max_distance_pips=None, current_atr=None):
        """
        Cancel pending orders that are too old or too far from current price
        
        This prevents accumulation of stale orders that will never trigger
        
        IMPROVED: Distance threshold now scales with ATR to prevent spam cancellations
        during high volatility periods.
        
        current_price: current market price
        max_age_hours: cancel orders older than this (default 1 hour for M1)
        max_distance_pips: cancel orders farther than this (default: 3x current ATR)
        current_atr: current ATR in price units (used to calculate dynamic threshold)
        Returns: list of cancelled order dicts
        """
        from datetime import timedelta
        
        cancelled_orders = []
        current_time = datetime.now()
        
        # =====================================================================
        # FIX: Dynamic max_distance based on CURRENT ATR to prevent spam
        # Old behavior: Fixed 100 pips caused spam when ATR is 96 pips
        # New behavior: 3x ATR gives room for volatility (e.g., ATR=96 -> 288 pips)
        # =====================================================================
        if max_distance_pips is None:
            if current_atr is not None and current_atr > 0:
                # Use 3x current ATR as threshold (in pips)
                atr_pips = utils.price_to_pips(current_atr)
                max_distance_pips = max(150, atr_pips * 3)  # Minimum 150 pips
                self.logger.debug(
                    f"Dynamic cancel threshold: {max_distance_pips:.0f} pips (3x ATR={atr_pips:.1f})"
                )
            else:
                # Fallback: use 200 pips (was 100 - too aggressive)
                max_distance_pips = 200
        
        max_distance = utils.pips_to_price(max_distance_pips)
        
        for order in self.pending_orders[:]:
            cancel_reason = None
            
            # Check age
            order_age = current_time - order['timestamp']
            if order_age > timedelta(hours=max_age_hours):
                cancel_reason = f"too old ({order_age.total_seconds()/3600:.1f} hours)"
            
            # Check distance from current price
            distance = abs(order['price'] - current_price)
            if distance > max_distance:
                cancel_reason = f"too far ({utils.price_to_pips(distance):.0f} pips > {max_distance_pips:.0f} limit)"
            
            if cancel_reason:
                self.pending_orders.remove(order)
                cancelled_orders.append(order)
                self.logger.info(
                    f"Cancelled pending order: {order['type']} @ {order['price']:.2f} - {cancel_reason}"
                )
        
        return cancelled_orders
    
    # ========================================
    # STATE MANAGEMENT
    # ========================================
    
    def add_position(self, position_dict):
        """Add a new open position"""
        self.open_positions.append(position_dict)
        self.logger.info(f"Position added: {position_dict['type']} @ {position_dict['price']:.2f}")
    
    def remove_position(self, ticket):
        """Remove a closed position and cleanup tracking"""
        self.open_positions = [p for p in self.open_positions if p.get('ticket') != ticket]
        # Cleanup TF tracking (both local and persistent state)
        if ticket in self.trend_follow_tickets:
            self.trend_follow_tickets.discard(ticket)
            self.state_manager.remove_trend_follow_ticket(ticket)
            self.state_manager.save_state()  # Immediate save for crash protection
        self.logger.info(f"Position removed: ticket {ticket}")
    
    def get_position_count(self):
        """Get number of open positions"""
        return len(self.open_positions)
    
    def get_position_counts_by_type(self):
        """
        Get separate counts for Grid and Trend Following positions
        
        Returns: dict with 'grid', 'trend_follow', 'total' counts
        """
        grid_count = 0
        tf_count = 0
        
        for pos in self.open_positions:
            ticket = pos.get('ticket')
            comment = pos.get('comment', '')
            
            # Check if Trend Following position
            is_tf = ticket in self.trend_follow_tickets
            if 'TF_BUY' in comment or 'TF_SEL' in comment:
                is_tf = True
                if ticket:
                    self.trend_follow_tickets.add(ticket)
            
            if is_tf:
                tf_count += 1
            else:
                grid_count += 1
        
        return {
            'grid': grid_count,
            'trend_follow': tf_count,
            'total': grid_count + tf_count
        }

    def sync_trend_follow_tickets(self):
        """
        Sync trend_follow_tickets set with actual open positions
        Removes tickets that are no longer open in MT5
        """
        if not self.trend_follow_tickets:
            return
            
        current_tickets = {p.get('ticket') for p in self.open_positions if p.get('ticket')}
        # Keep only tickets that are still in open_positions
        self.trend_follow_tickets = {t for t in self.trend_follow_tickets if t in current_tickets}
        
        if len(self.trend_follow_tickets) > 0:
            self.logger.debug(f"Synced TF tickets: {list(self.trend_follow_tickets)}")

    def _save_all_state(self, regime, trend_direction=None):
        """
        Save ALL important state to StateManager for restart recovery
        
        This ensures NO tracking is lost when bot restarts:
        - Regime state
        - Trend direction
        - Trend Following tickets
        
        regime: current regime string
        trend_direction: current trend direction (optional)
        """
        try:
            # Update regime
            self.state_manager.set_previous_regime(regime)
            self.state_manager.set_current_regime(regime)
            
            # Update trend direction
            if trend_direction:
                self.state_manager.set_previous_trend_direction(trend_direction)
                self.state_manager.set_current_trend_direction(trend_direction)
            
            # Update TF tickets (CRITICAL - this was lost before)
            self.state_manager.set_trend_follow_tickets(self.trend_follow_tickets)
            
            # Save to disk
            self.state_manager.save_state()
            
            self.logger.debug(
                f"State saved: regime={regime}, trend={trend_direction}, "
                f"TF_tickets={len(self.trend_follow_tickets)}"
            )
            
        except Exception as e:
            self.logger.warning(f"Failed to save state: {e}")
    
    def save_state_periodic(self):
        """
        Periodic state save - call this from main loop
        Ensures state is saved even if bot crashes
        """
        try:
            self.state_manager.set_previous_regime(self.previous_regime)
            self.state_manager.set_previous_trend_direction(self.previous_trend_direction)
            self.state_manager.set_trend_follow_tickets(self.trend_follow_tickets)
            self.state_manager.save_state()
        except Exception as e:
            self.logger.warning(f"Failed to save periodic state: {e}")


# ========================================
# MAIN - Test strategy
# ========================================
if __name__ == "__main__":
    print("Testing Grid Strategy...")
    
    # Initialize dependencies
    rm = RiskManager(initial_balance=10000)
    ml = MLRegimePredictor()  # Will use defaults if no model trained
    
    # Initialize strategy
    strategy = GridStrategy(risk_manager=rm, ml_predictor=ml)
    
    # Test 1: Calculate grid levels
    print("\n1. Testing grid level calculation:")
    current_price = 2000.0
    levels = strategy.calculate_grid_levels(current_price, num_levels=3)
    print(f"   Current price: {current_price}")
    print(f"   BUY levels: {levels['BUY']}")
    print(f"   SELL levels: {levels['SELL']}")
    
    # Test 2: Entry signals
    print("\n2. Testing entry signal generation:")
    signals = strategy.get_entry_signals(current_price, 10000)
    print(f"   Generated {len(signals)} signals")
    if signals:
        for sig in signals[:2]:
            print(f"   {sig['action']} @ {sig['price']:.2f}, SL={sig['sl']:.2f}, TP={sig['tp']:.2f}")
    
    # Test 3: Breakeven
    print("\n3. Testing breakeven logic:")
    test_position = {
        'type': 'BUY',
        'price': 2000.0,
        'sl': 1995.0,
        'tp': 2050.0,
        'volume': 0.1,
        'ticket': 123
    }
    strategy.add_position(test_position)
    modified = strategy.check_breakeven([test_position], current_price=2015.5)
    if modified:
        print(f"   Breakeven triggered, new SL: {modified[0]['sl']:.2f}")
    else:
        print(f"   Breakeven not triggered")
    
    # Test 4: Trailing stop
    print("\n4. Testing trailing stop:")
    modified = strategy.apply_trailing_stop([test_position], current_price=2030.0)
    if modified:
        print(f"   Trailing stop applied, new SL: {modified[0]['sl']:.2f}")
    else:
        print(f"   Trailing not activated")
    
    print("\n✓ Grid Strategy tested successfully")
