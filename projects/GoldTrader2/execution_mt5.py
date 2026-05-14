"""
Adaptive M1 Gold Grid Bot - MT5 Execution Module
Live bridge to MetaTrader 5 for order execution and monitoring
"""

import MetaTrader5 as mt5
from datetime import datetime
import config
import utils

logger = utils.setup_logging()

# ========================================
# RETRY ERROR CODES - Errors that can be retried
# ========================================
RETRY_ERROR_CODES = {
    10006,  # Request timeout
    10031,  # No network connection
    10004,  # Server busy
    10036,  # Requote (price changed)
}
MAX_RETRIES = 3
RETRY_BASE_DELAY = 0.5  # Exponential backoff base delay in seconds


def parse_trade_comment_metadata(comment: str, default_regime: str, default_session: str):
    """Extract regime/session hints from MT5 comment text."""
    regime = default_regime or 'NOT_SPECIFIED'
    session = default_session or 'NOT_SPECIFIED'

    if not comment:
        return regime, session

    text = comment.upper()
    if 'SIDEWAYS' in text:
        regime = 'SIDEWAYS'
    elif 'TREND' in text:
        if 'MILD' in text:
            regime = 'MILD_TREND'
        elif 'STRONG' in text:
            regime = 'STRONG_TREND'
        else:
            regime = 'TRENDING'

    return regime, session


def map_mt5_history_trade(mt5_trade, default_regime: str, default_session: str):
    """Map raw MT5 history trade to the logger-friendly dict with metadata."""
    comment = mt5_trade.get('comment', '')
    regime, session = parse_trade_comment_metadata(comment, default_regime, default_session)

    return {
        'ticket': mt5_trade['ticket'],
        'symbol': mt5_trade['symbol'],
        'type': mt5_trade['type'],
        'volume': mt5_trade['volume'],
        'entry_price': mt5_trade['entry_price'],
        'exit_price': mt5_trade['exit_price'],
        'sl': 0,  # Not available from history
        'tp': 0,  # Not available from history
        'profit_usd': mt5_trade['profit_usd'],
        'profit_pips': mt5_trade['profit_pips'],
        'comment': comment,
        'magic': mt5_trade['magic'],
        'open_time': mt5_trade['entry_time'],
        'close_time': mt5_trade['exit_time'],
        'position_id': mt5_trade['position_id'],
        'regime': regime,
        'session': session,
    }


def sanitize_comment(comment):
    """
    Sanitize comment for MT5 compatibility
    - Max 31 characters
    - Remove special characters like []
    - Ensure ASCII only (no Unicode)
    - Ensure string type
    
    comment: original comment string
    Returns: sanitized comment
    """
    # Handle None or non-string types
    if comment is None:
        return ""
    
    # Convert to string if not already
    if not isinstance(comment, str):
        try:
            comment = str(comment)
        except Exception:
            return ""
    
    # Remove empty strings early
    if not comment:
        return ""
    
    # Remove non-ASCII characters (encode to ASCII, ignore errors)
    try:
        comment = comment.encode('ascii', 'ignore').decode('ascii')
    except Exception:
        return ""
    
    # Remove invalid characters that MT5 doesn't accept
    invalid_chars = ['[', ']', '{', '}', '<', '>', '|', '@', '#', '$', '%', '^', '&', '*', '(', ')', '=', '+', '/', '\\', '"', "'", '`', '~']
    for char in invalid_chars:
        comment = comment.replace(char, '')
    
    # Replace multiple spaces with single space
    while '  ' in comment:
        comment = comment.replace('  ', ' ')
    
    # Strip leading/trailing whitespace
    comment = comment.strip()
    
    # Limit to 31 characters (MT5 max)
    if len(comment) > 31:
        comment = comment[:31]
    
    return comment

class MT5Executor:
    """
    MT5 Execution Bridge
    
    Handles all interactions with MetaTrader 5:
    - Connection management
    - Market/pending order execution
    - Order modification and closing
    - Position and order monitoring
    - Account info retrieval
    """
    
    def __init__(self):
        """Initialize MT5 Executor"""
        self.logger = logger
        self.connected = False
        self.symbol = config.SYMBOL
        self.magic = config.MAGIC_NUMBER
        
        # Track unprotected positions (Error 10016 retry queue)
        self.unprotected_positions = {}  # {ticket: {'sl': target_sl, 'tp': target_tp, 'timestamp': datetime}}
    
    # ========================================
    # CONNECTION MANAGEMENT
    # ========================================
    
    def connect(self):
        """
        Connect to MetaTrader 5 terminal
        
        Returns: True if successful
        """
        if not mt5.initialize():
            error = mt5.last_error()
            self.logger.error(f"MT5 initialization failed: {error}")
            return False
        
        # Login if credentials provided
        if config.MT5_LOGIN and config.MT5_PASSWORD and config.MT5_SERVER:
            authorized = mt5.login(
                login=config.MT5_LOGIN,
                password=config.MT5_PASSWORD,
                server=config.MT5_SERVER
            )
            
            if not authorized:
                error = mt5.last_error()
                self.logger.error(f"MT5 login failed: {error}")
                mt5.shutdown()
                return False
            
            self.logger.info(f"MT5 logged in: Account {config.MT5_LOGIN}")
        else:
            self.logger.info("MT5 initialized (no login credentials provided)")
        
        # Get symbol info
        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            self.logger.error(f"Symbol {self.symbol} not found")
            mt5.shutdown()
            return False
        
        # Enable symbol in MarketWatch
        if not symbol_info.visible:
            if not mt5.symbol_select(self.symbol, True):
                self.logger.error(f"Failed to enable {self.symbol}")
                mt5.shutdown()
                return False
        
        self.connected = True
        self.logger.info(f"MT5 connected successfully, Symbol: {self.symbol}")
        return True
    
    def disconnect(self):
        """Disconnect from MetaTrader 5"""
        if self.connected:
            mt5.shutdown()
            self.connected = False
            self.logger.info("MT5 disconnected")
    
    # ========================================
    # UNPROTECTED POSITION HANDLING (Error 10016)
    # ========================================
    
    def add_unprotected_position(self, ticket, target_sl, target_tp):
        """
        Track position that needs SL/TP added (failed due to Error 10016)
        
        ticket: position ticket
        target_sl: desired stop loss price
        target_tp: desired take profit price
        """
        self.unprotected_positions[ticket] = {
            'sl': target_sl,
            'tp': target_tp,
            'timestamp': datetime.now()
        }
        sl_display = f"{target_sl:.2f}" if target_sl is not None else "None"
        tp_display = f"{target_tp:.2f}" if target_tp is not None else "None"
        self.logger.critical(
            f"UNPROTECTED POSITION: #{ticket} needs SL={sl_display}, TP={tp_display}"
        )
    
    def retry_unprotected_positions(self):
        """
        Retry adding SL/TP to unprotected positions
        
        This method should be called every iteration in the main loop.
        It handles positions that failed to get SL/TP set due to Error 10016.
        """
        if not self.unprotected_positions:
            return
        
        closed = []
        for ticket, info in list(self.unprotected_positions.items()):
            age_seconds = (datetime.now() - info['timestamp']).total_seconds()
            
            # Check if position still exists
            position = mt5.positions_get(ticket=ticket)
            if not position:
                self.logger.info(f"Position #{ticket} no longer exists, removing from unprotected queue")
                closed.append(ticket)
                continue
            
            # Try to add SL/TP
            if self.modify_order(ticket, new_sl=info['sl'], new_tp=info['tp']):
                self.logger.info(f"SUCCESS: Added SL/TP to previously unprotected #{ticket}")
                closed.append(ticket)
            else:
                max_unprotected_seconds = getattr(config, 'MAX_UNPROTECTED_POSITION_SECONDS', 60)
                if age_seconds > max_unprotected_seconds:
                    # Close position if still unprotected for too long
                    self.logger.critical(
                        f"EMERGENCY CLOSE: Unprotected position #{ticket} for {age_seconds:.0f}s"
                    )
                    if self.close_position(ticket):
                        self.logger.info(f"Emergency closed unprotected position #{ticket}")
                    closed.append(ticket)
                else:
                    self.logger.warning(
                        f"Retry failed for #{ticket}, age: {age_seconds:.0f}s / {max_unprotected_seconds}s"
                    )
        
        for ticket in closed:
            del self.unprotected_positions[ticket]
    
    def get_symbol_min_distance(self, symbol=None):
        """
        Get minimum distance for SL/TP from broker
        
        symbol: symbol name (uses self.symbol if None)
        Returns: minimum distance in pips
        """
        if symbol is None:
            symbol = self.symbol
        
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            self.logger.warning(f"Cannot get symbol info for {symbol}, using default 10 pips")
            return 10
        
        # Get stop level (in points)
        stops_level = symbol_info.trade_stops_level
        
        # Convert to pips (for XAUUSD: 1 pip = 10 points)
        point = symbol_info.point
        pip_size = 0.01  # For gold
        pips = stops_level * point / pip_size
        
        # Minimum safety: at least 10 pips
        min_pips = max(pips, 10)
        
        self.logger.debug(f"Symbol {symbol} min distance: {min_pips:.1f} pips (stops_level={stops_level})")
        return min_pips
    
    def check_connection(self):
        """
        Check if connection is still alive
        
        Returns: True if connected
        """
        if not self.connected:
            return False
        
        # Try to get terminal info
        terminal_info = mt5.terminal_info()
        if terminal_info is None:
            self.logger.warning("MT5 connection lost")
            self.connected = False
            return False
        
        return True
    
    def is_autotrading_enabled(self):
        """
        Check if AutoTrading is enabled in MT5 terminal
        
        Returns: True if AutoTrading is enabled, False otherwise
        """
        terminal_info = mt5.terminal_info()
        if terminal_info is None:
            self.logger.warning("Cannot get terminal info for AutoTrading check")
            return False
        
        # trade_allowed = True if AutoTrading button is enabled
        return terminal_info.trade_allowed
    
    def get_min_distance_price(self, symbol=None):
        """
        Get minimum distance for SL/TP in price terms (not pips)
        
        symbol: symbol name (uses self.symbol if None)
        Returns: minimum distance in price units
        """
        min_pips = self.get_symbol_min_distance(symbol)
        return min_pips * 0.01  # Convert pips to price for gold
    
    def validate_order_request(self, symbol, order_type, volume, price, sl=None, tp=None):
        """
        Validate order request before sending to MT5
        Pre-validates all parameters to catch issues before order_send
        
        symbol: trading symbol
        order_type: 'BUY', 'SELL', 'BUY_LIMIT', 'SELL_LIMIT', etc.
        volume: lot size
        price: order price
        sl: stop loss price (optional)
        tp: take profit price (optional)
        
        Returns: (is_valid, error_message)
        """
        errors = []
        
        # Check symbol
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            errors.append(f"Symbol {symbol} not found")
            return (False, "; ".join(errors))
        
        if not symbol_info.visible:
            errors.append(f"Symbol {symbol} not visible in MarketWatch")
        
        # Check if trading is allowed
        if not symbol_info.trade_mode == mt5.SYMBOL_TRADE_MODE_FULL:
            errors.append(f"Trading not allowed for {symbol}")
        
        # Check volume
        if volume < symbol_info.volume_min:
            errors.append(f"Volume too small: {volume} < {symbol_info.volume_min}")
        if volume > symbol_info.volume_max:
            errors.append(f"Volume too large: {volume} > {symbol_info.volume_max}")
        
        # Get current tick for price validation
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            errors.append(f"Cannot get current price for {symbol}")
            return (False, "; ".join(errors))
        
        # Calculate minimum distance with spread protection
        current_spread = abs(tick.ask - tick.bid)
        min_distance = self.get_min_distance_price(symbol)
        safe_min_distance = max(min_distance * 1.2, current_spread * 2)
        
        # Determine reference price for SL/TP validation
        if order_type.upper() in ['BUY', 'BUY_LIMIT', 'BUY_STOP']:
            ref_price = tick.ask if order_type.upper() == 'BUY' else price
        else:
            ref_price = tick.bid if order_type.upper() == 'SELL' else price
        
        # Check SL distance
        if sl is not None:
            sl_distance = abs(ref_price - sl)
            if sl_distance < safe_min_distance:
                errors.append(
                    f"SL too close: {sl_distance*100:.1f} pips < min {safe_min_distance*100:.1f} pips"
                )
        
        # Check TP distance
        if tp is not None:
            tp_distance = abs(ref_price - tp)
            if tp_distance < safe_min_distance:
                errors.append(
                    f"TP too close: {tp_distance*100:.1f} pips < min {safe_min_distance*100:.1f} pips"
                )
        
        # Validate SL/TP direction
        if order_type.upper() in ['BUY', 'BUY_LIMIT', 'BUY_STOP']:
            if sl is not None and sl >= ref_price:
                errors.append(f"BUY SL must be below entry price: SL={sl:.2f} >= Entry={ref_price:.2f}")
            if tp is not None and tp <= ref_price:
                errors.append(f"BUY TP must be above entry price: TP={tp:.2f} <= Entry={ref_price:.2f}")
        else:
            if sl is not None and sl <= ref_price:
                errors.append(f"SELL SL must be above entry price: SL={sl:.2f} <= Entry={ref_price:.2f}")
            if tp is not None and tp >= ref_price:
                errors.append(f"SELL TP must be below entry price: TP={tp:.2f} >= Entry={ref_price:.2f}")
        
        is_valid = len(errors) == 0
        return (is_valid, "; ".join(errors) if errors else "OK")
    
    # ========================================
    # ORDER EXECUTION
    # ========================================
    
    def place_market_order(self, symbol, volume, order_type, sl=None, tp=None, comment=""):
        """
        Place a market order (BUY or SELL) with SL/TP included in the same request
        to avoid Invalid Stops error on fast-moving markets.
        
        symbol: trading symbol
        volume: lot size
        order_type: 'BUY' or 'SELL'
        sl: stop loss price (optional)
        tp: take profit price (optional)
        comment: order comment
        Returns: order result dict or None
        """
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return None
        
        # CRITICAL: Check AutoTrading before placing any order
        if not self.is_autotrading_enabled():
            self.logger.error(
                "AutoTrading DISABLED in MT5 terminal! "
                "Please enable AutoTrading button (Ctrl+E) before trading."
            )
            return None
        
        # Get current price
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            self.logger.error(f"Failed to get tick for {symbol}")
            return None
        
        # Determine order type and price
        if order_type.upper() == 'BUY':
            mt5_order_type = mt5.ORDER_TYPE_BUY
            price = tick.ask
        elif order_type.upper() == 'SELL':
            mt5_order_type = mt5.ORDER_TYPE_SELL
            price = tick.bid
        else:
            self.logger.error(f"Invalid order type: {order_type}")
            return None
        
        # Get symbol info for validation
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info is None:
            self.logger.error(f"Symbol {symbol} not found")
            return None
        
        # Validate volume
        min_volume = symbol_info.volume_min
        max_volume = symbol_info.volume_max
        step_volume = symbol_info.volume_step
        
        # Round volume to step
        if step_volume > 0:
            volume = round(volume / step_volume) * step_volume
        volume = max(min_volume, min(max_volume, volume))
        volume = round(volume, 2)  # Ensure 2 decimal places
        
        if volume < min_volume:
            self.logger.error(f"Volume {volume} below minimum {min_volume}")
            return None
        
        # Use IOC filling mode as default - most brokers support this
        # If broker doesn't support IOC, the order will fail with error 10030
        # In that case, we'll retry with FOK
        filling_mode = mt5.ORDER_FILLING_IOC
        
        # Prepare request
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": mt5_order_type,
            "price": price,
            "deviation": 20,
            "magic": self.magic,
            "comment": sanitize_comment(comment),
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_mode,
        }
        
        # Get minimum distance for SL/TP validation with spread protection
        min_distance_pips = self.get_symbol_min_distance(symbol)
        min_distance = min_distance_pips * 0.01  # Convert to price for gold
        current_spread = abs(tick.ask - tick.bid)
        # Use 50% buffer + spread×3 for high volatility (was 20% + spread×2)
        safe_min_distance = max(min_distance * 1.5, current_spread * 3, 0.15)  # At least 15 pips
        
        # AUTO-FIX SL: Recalculate relative to LIVE execution price, not stale signal price
        # This is the root fix for "SL on wrong side" errors
        import math
        adjusted_sl = sl
        if sl is not None:
            try:
                if math.isnan(sl) or math.isinf(sl):
                    adjusted_sl = None
                    self.logger.warning(f"SL was NaN/Inf, removed")
            except (TypeError, ValueError):
                adjusted_sl = None
        if adjusted_sl is not None:
            if order_type.upper() == 'BUY':
                # For BUY, SL must be below execution price (use ask price)
                if adjusted_sl >= price:
                    # SL is on wrong side - recalculate from live price
                    sl_distance = abs(price - sl) if sl != price else safe_min_distance
                    adjusted_sl = price - max(sl_distance, safe_min_distance)
                    self.logger.warning(
                        f"Auto-fixed BUY SL from wrong side: {sl:.2f} -> {adjusted_sl:.2f} "
                        f"(price={price:.2f}, was {sl - price:.2f} above)"
                    )
                elif abs(price - adjusted_sl) < safe_min_distance:
                    adjusted_sl = price - safe_min_distance
                    self.logger.info(
                        f"Auto-fixed SL: {sl:.2f} -> {adjusted_sl:.2f} "
                        f"(min distance {min_distance_pips:.1f} pips)"
                    )
            else:
                # For SELL, SL must be above execution price (use bid price)
                if adjusted_sl <= price:
                    sl_distance = abs(price - sl) if sl != price else safe_min_distance
                    adjusted_sl = price + max(sl_distance, safe_min_distance)
                    self.logger.warning(
                        f"Auto-fixed SELL SL from wrong side: {sl:.2f} -> {adjusted_sl:.2f} "
                        f"(price={price:.2f}, was {price - sl:.2f} below)"
                    )
                elif abs(price - adjusted_sl) < safe_min_distance:
                    adjusted_sl = price + safe_min_distance
                    self.logger.info(
                        f"Auto-fixed SL: {sl:.2f} -> {adjusted_sl:.2f} "
                        f"(min distance {min_distance_pips:.1f} pips)"
                    )
        
        # AUTO-FIX TP if too close
        # Guard: tp=0, NaN, or Inf means "no TP" (e.g., pure trailing mode)
        import math
        adjusted_tp = None
        if tp is not None and tp != 0:
            try:
                if not (math.isnan(tp) or math.isinf(tp)):
                    adjusted_tp = tp
            except (TypeError, ValueError):
                adjusted_tp = None
        if adjusted_tp is not None:
            tp_distance = abs(price - adjusted_tp)
            if tp_distance < safe_min_distance:
                if order_type.upper() == 'BUY':
                    adjusted_tp = price + safe_min_distance
                else:
                    adjusted_tp = price - safe_min_distance
                self.logger.info(
                    f"Auto-fixed TP: {tp:.2f} -> {adjusted_tp:.2f} "
                    f"(min distance {min_distance_pips:.1f} pips)"
                )
        
        # Add SL and TP if provided (use adjusted values)
        if adjusted_sl is not None:
            request["sl"] = adjusted_sl
        if adjusted_tp is not None:
            request["tp"] = adjusted_tp
        
        # Log request details for debugging
        sl_str = f"{adjusted_sl:.2f}" if adjusted_sl else "None"
        tp_str = f"{adjusted_tp:.2f}" if adjusted_tp else "None"
        self.logger.debug(
            f"Market order request: {order_type} {volume} {symbol} @ {price:.2f}, "
            f"SL={sl_str}, TP={tp_str}"
        )
        
        # Send order with retry logic for network/requote errors
        import time as time_module
        result = None
        
        for attempt in range(MAX_RETRIES):
            # Refresh tick on retry for requote handling
            if attempt > 0:
                tick = mt5.symbol_info_tick(symbol)
                if tick is not None:
                    new_price = tick.ask if order_type.upper() == 'BUY' else tick.bid
                    request["price"] = new_price
                    self.logger.debug(f"Retry {attempt + 1}: Refreshed price to {new_price:.2f}")
            
            result = mt5.order_send(request)
            
            if result is None:
                error = mt5.last_error()
                self.logger.error(f"order_send failed (attempt {attempt + 1}): {error}")
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Success
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                break
            
            # Error 10036 (Requote) - refresh price and retry immediately
            if result.retcode == 10036:
                self.logger.warning(f"Requote - refreshing price and retrying (attempt {attempt + 1})...")
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY)
                continue
            
            # Network/timeout errors - retry with exponential backoff
            if result.retcode in RETRY_ERROR_CODES:
                self.logger.warning(
                    f"Retryable error {result.retcode} (attempt {attempt + 1}/{MAX_RETRIES})"
                )
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Non-retryable error - exit loop
            break
        
        if result is None:
            error = mt5.last_error()
            self.logger.error(f"order_send failed after {MAX_RETRIES} attempts: {error}")
            return None
        
        # Handle error 10011 (Invalid request) - log details for debugging
        if result.retcode == 10011:
            self.logger.error(
                f"Error 10011 (Invalid request): {result.comment}. "
                f"Request details: Type={order_type}, Vol={volume}, Price={price:.2f}, "
                f"SL={sl_str}, TP={tp_str}, Symbol={symbol}"
            )
            return None
        
        # Handle error 10030 (Unsupported filling mode) - retry with FOK
        if result.retcode == 10030:
            self.logger.warning(
                f"Error 10030 (Unsupported filling IOC). Retrying with FOK..."
            )
            request["type_filling"] = mt5.ORDER_FILLING_FOK
            result = mt5.order_send(request)
            
            if result is None or result.retcode not in [mt5.TRADE_RETCODE_DONE, 10030]:
                # If FOK also fails, try RETURN
                self.logger.warning("FOK also failed, trying RETURN...")
                request["type_filling"] = mt5.ORDER_FILLING_RETURN
                result = mt5.order_send(request)
        
        # Handle error 10016 (Invalid stops) - Use WIDER SL/TP distances and retry
        # This is safer than placing order without SL/TP then modifying
        # Store original intended distances to restore after execution
        original_sl_distance = abs(price - sl) if sl is not None and price != 0 else None
        original_tp_distance = abs(price - tp) if tp is not None and price != 0 else None
        
        if result.retcode == 10016:
            self.logger.warning(
                f"Error 10016 (Invalid stops). Widening SL/TP distances and retrying..."
            )
            
            # Get fresh tick for accurate price
            tick = mt5.symbol_info_tick(symbol)
            if tick is not None:
                price = tick.ask if order_type.upper() == 'BUY' else tick.bid
                request["price"] = price
                
                # Get actual broker stop level for precise minimum
                symbol_info = mt5.symbol_info(symbol)
                broker_stops_level = 0
                if symbol_info is not None:
                    broker_stops_level = symbol_info.trade_stops_level * symbol_info.point
                
                # Use wider distance: max of broker requirement, spread×4, and 30 pips minimum
                current_spread = abs(tick.ask - tick.bid)
                wider_safe_distance = max(broker_stops_level * 1.5, current_spread * 4, 0.30)  # At least 30 pips for Gold
                
                # Recalculate SL/TP with wider distances
                if sl is not None:
                    if order_type.upper() == 'BUY':
                        adjusted_sl = price - wider_safe_distance
                    else:
                        adjusted_sl = price + wider_safe_distance
                    request["sl"] = adjusted_sl
                    self.logger.info(f"Widened SL to {adjusted_sl:.2f} (distance: {wider_safe_distance*100:.0f} pips)")
                
                if tp is not None:
                    if order_type.upper() == 'BUY':
                        adjusted_tp = price + wider_safe_distance
                    else:
                        adjusted_tp = price - wider_safe_distance
                    request["tp"] = adjusted_tp
                    self.logger.info(f"Widened TP to {adjusted_tp:.2f} (distance: {wider_safe_distance*100:.0f} pips)")
                
                # Retry with wider SL/TP
                result = mt5.order_send(request)
                
                # If STILL failing with 10016, then place without SL/TP and modify
                if result is not None and result.retcode == 10016:
                    self.logger.warning(
                        f"Error 10016 persists. Placing order without SL/TP (RISKY)..."
                    )
                    # Store original SL/TP to add later
                    original_sl = adjusted_sl
                    original_tp = adjusted_tp
                    
                    # Remove SL/TP and retry
                    request.pop("sl", None)
                    request.pop("tp", None)
                    result = mt5.order_send(request)
                    
                    if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                        self.logger.error(f"Final retry failed: {result.retcode if result else 'None'}")
                        return None
                    
                    # Order placed without SL/TP - try to add via modify with retries
                    ticket = result.order
                    import time as time_module
                    time_module.sleep(0.5)  # Brief delay for order to be registered
                    
                    if original_sl is not None or original_tp is not None:
                        self.logger.warning(f"Order {ticket} placed WITHOUT SL/TP, attempting to add via modify...")
                        
                        # Try multiple times with increasing delays
                        modify_success = False
                        for modify_attempt in range(3):
                            time_module.sleep(0.3 * (modify_attempt + 1))
                            modify_success = self.modify_order(ticket, new_sl=original_sl, new_tp=original_tp)
                            if modify_success:
                                sl_display = f"{original_sl:.2f}" if original_sl is not None else "None"
                                tp_display = f"{original_tp:.2f}" if original_tp is not None else "None"
                                self.logger.info(
                                    f"Successfully added SL={sl_display}, TP={tp_display} "
                                    f"to order {ticket} (attempt {modify_attempt + 1})"
                                )
                                adjusted_sl = original_sl
                                adjusted_tp = original_tp
                                break
                        
                        if not modify_success:
                            sl_display = f"{original_sl:.2f}" if original_sl is not None else "None"
                            tp_display = f"{original_tp:.2f}" if original_tp is not None else "None"
                            self.logger.error(
                                f"CRITICAL: Failed to add SL/TP to order {ticket} after 3 attempts! "
                                f"Attempted SL={sl_display}, TP={tp_display}. "
                                f"MANUAL INTERVENTION REQUIRED - Position is UNPROTECTED!"
                            )
                            # WARNING: Do NOT set adjusted_sl/tp to None - caller needs to know SL/TP failed
                            adjusted_sl = None
                            adjusted_tp = None
                    else:
                        adjusted_sl = None
                        adjusted_tp = None
        
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            self.logger.error(
                f"Order failed: {result.retcode}, {result.comment}"
            )
            return None
        
        self.logger.info(
            f"Market order placed: {order_type} {volume} {symbol} @ {price:.2f}, "
            f"Ticket: {result.order}"
        )
        
        # CRITICAL: Recalculate SL/TP based on ACTUAL execution price (result.price)
        # This handles slippage and ensures SL/TP distances are correct from actual entry
        actual_price = result.price
        final_sl = adjusted_sl
        final_tp = adjusted_tp
        
        # Check if there was significant slippage (more than 10 pips for Gold)
        slippage_pips = abs(actual_price - price) * 100  # Convert to pips
        
        if slippage_pips > 10 and (sl is not None or tp is not None):
            self.logger.warning(
                f"Significant slippage detected: {slippage_pips:.1f} pips "
                f"(requested {price:.2f}, executed {actual_price:.2f})"
            )
            
            # Recalculate SL/TP based on actual execution price
            # Use the ORIGINAL intended SL/TP distances (saved before Error 10016 handling)
            if sl is not None:
                # Use saved original distance, or calculate from current values
                intended_sl_distance = original_sl_distance if original_sl_distance else abs(price - sl)
                # Fallback to default 50 pips if distance is invalid
                if intended_sl_distance < 0.01:
                    intended_sl_distance = 0.50
                
                # Ensure minimum distance (consistent with place_order: 1.5x + spread×3 + 15 pips min)
                current_spread = abs(tick.ask - tick.bid) if tick else 0.10
                safe_sl_distance = max(intended_sl_distance, min_distance * 1.5, current_spread * 3, 0.15)
                
                if order_type.upper() == 'BUY':
                    final_sl = actual_price - safe_sl_distance
                else:
                    final_sl = actual_price + safe_sl_distance
                
                self.logger.info(
                    f"Recalculated SL for slippage: {adjusted_sl:.2f} -> {final_sl:.2f} "
                    f"(original distance: {intended_sl_distance*100:.0f} pips, safe: {safe_sl_distance*100:.0f} pips)"
                )
            
            if tp is not None:
                # Use saved original distance, or calculate from current values
                intended_tp_distance = original_tp_distance if original_tp_distance else abs(price - tp)
                # Fallback to default 50 pips if distance is invalid
                if intended_tp_distance < 0.01:
                    intended_tp_distance = 0.50
                
                # Ensure minimum distance (consistent with place_order: 1.5x + spread×3 + 15 pips min)
                current_spread = abs(tick.ask - tick.bid) if tick else 0.10
                safe_tp_distance = max(intended_tp_distance, min_distance * 1.5, current_spread * 3, 0.15)
                
                if order_type.upper() == 'BUY':
                    final_tp = actual_price + safe_tp_distance
                else:
                    final_tp = actual_price - safe_tp_distance
                
                self.logger.info(
                    f"Recalculated TP for slippage: {adjusted_tp:.2f} -> {final_tp:.2f} "
                    f"(original distance: {intended_tp_distance*100:.0f} pips, safe: {safe_tp_distance*100:.0f} pips)"
                )
            
            # Modify the position with corrected SL/TP
            if final_sl != adjusted_sl or final_tp != adjusted_tp:
                import time as time_module
                time_module.sleep(0.3)  # Brief delay for position to be registered
                
                modify_success = self.modify_order(result.order, new_sl=final_sl, new_tp=final_tp)
                if modify_success:
                    sl_display = f"{final_sl:.2f}" if final_sl is not None else "None"
                    tp_display = f"{final_tp:.2f}" if final_tp is not None else "None"
                    self.logger.info(
                        f"Successfully updated SL/TP for slippage: SL={sl_display}, TP={tp_display}"
                    )
                else:
                    self.logger.warning(
                        f"Failed to update SL/TP for slippage. Current SL/TP may not be optimal."
                    )
                    # Keep the original adjusted values if modify failed
                    final_sl = adjusted_sl
                    final_tp = adjusted_tp
        
        return {
            'ticket': result.order,
            'volume': volume,
            'price': result.price,
            'sl': final_sl,
            'tp': final_tp,
            'type': order_type,
            'comment': comment
        }
    
    def place_pending_order(self, symbol, volume, order_type, price, sl=None, tp=None, comment=""):
        """
        Place a pending order (BUY_LIMIT, SELL_LIMIT, BUY_STOP, SELL_STOP)
        
        symbol: trading symbol
        volume: lot size
        order_type: 'BUY_LIMIT', 'SELL_LIMIT', 'BUY_STOP', 'SELL_STOP'
        price: pending order price
        sl: stop loss price (optional)
        tp: take profit price (optional)
        comment: order comment
        Returns: order result dict or None
        """
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return None
        
        # CRITICAL: Check AutoTrading before placing any order
        if not self.is_autotrading_enabled():
            self.logger.error(
                "AutoTrading DISABLED in MT5 terminal! "
                "Please enable AutoTrading button (Ctrl+E) before trading. "
                "Skipping pending order placement."
            )
            return None
        
        # Map order type
        order_type_map = {
            'BUY_LIMIT': mt5.ORDER_TYPE_BUY_LIMIT,
            'SELL_LIMIT': mt5.ORDER_TYPE_SELL_LIMIT,
            'BUY_STOP': mt5.ORDER_TYPE_BUY_STOP,
            'SELL_STOP': mt5.ORDER_TYPE_SELL_STOP
        }
        
        mt5_order_type = order_type_map.get(order_type.upper())
        if mt5_order_type is None:
            self.logger.error(f"Invalid pending order type: {order_type}")
            return None
        
        # Get current tick to validate price
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            self.logger.error(f"Cannot get tick for {symbol}")
            return None
        
        current_bid = tick.bid
        current_ask = tick.ask
        
        # Validate pending order price AND recalculate SL/TP if price is adjusted
        # This is CRITICAL to prevent TP hits with negative profit
        original_price = price
        
        if order_type.upper() == 'BUY_LIMIT':
            if price >= current_ask:
                new_price = current_ask - 0.1  # Place slightly below ask
                self.logger.warning(
                    f"BUY_LIMIT price {price:.2f} >= current ask {current_ask:.2f}, adjusting to {new_price:.2f}"
                )
                
                # RECALCULATE SL/TP to maintain same distance
                price_diff = original_price - new_price
                if sl is not None:
                    sl = sl - price_diff  # Move SL by same amount
                if tp is not None:
                    tp = tp - price_diff  # Move TP by same amount
                    self.logger.info(f"  Recalculated TP: {tp + price_diff:.2f} -> {tp:.2f} (maintaining distance)")
                
                price = new_price
                
        elif order_type.upper() == 'SELL_LIMIT':
            if price <= current_bid:
                new_price = current_bid + 0.1  # Place slightly above bid
                self.logger.warning(
                    f"SELL_LIMIT price {price:.2f} <= current bid {current_bid:.2f}, adjusting to {new_price:.2f}"
                )
                
                # RECALCULATE SL/TP to maintain same distance
                price_diff = new_price - original_price
                if sl is not None:
                    sl = sl + price_diff  # Move SL by same amount
                if tp is not None:
                    tp = tp + price_diff  # Move TP by same amount
                    self.logger.info(f"  Recalculated TP: {tp - price_diff:.2f} -> {tp:.2f} (maintaining distance)")
                
                price = new_price
        
        # Get minimum distance from broker
        min_distance_pips = self.get_symbol_min_distance(symbol)
        min_distance = min_distance_pips * 0.01  # Convert to price for gold
        
        # Validate SL distance
        if sl is not None:
            sl_distance = abs(price - sl)
            if sl_distance < min_distance:
                self.logger.warning(
                    f"SL distance {sl_distance*100:.1f} pips < min {min_distance_pips:.1f}, adjusting SL"
                )
                # Adjust SL to meet minimum distance
                if order_type.upper() in ['BUY_LIMIT', 'BUY_STOP']:
                    sl = price - min_distance
                else:
                    sl = price + min_distance
        
        # Validate TP distance
        if tp is not None:
            tp_distance = abs(price - tp)
            if tp_distance < min_distance:
                self.logger.warning(
                    f"TP distance {tp_distance*100:.1f} pips < min {min_distance_pips:.1f}, adjusting TP"
                )
                # Adjust TP to meet minimum distance
                if order_type.upper() in ['BUY_LIMIT', 'BUY_STOP']:
                    tp = price + min_distance
                else:
                    tp = price - min_distance
        
        # Prepare request
        request = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": volume,
            "type": mt5_order_type,
            "price": price,
            "magic": self.magic,
            "comment": sanitize_comment(comment),
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }
        
        # Add SL and TP if provided (guard against 0, NaN, Inf)
        import math
        if sl is not None:
            try:
                if not (math.isnan(sl) or math.isinf(sl) or sl == 0):
                    request["sl"] = sl
            except (TypeError, ValueError):
                pass
        if tp is not None:
            try:
                if not (math.isnan(tp) or math.isinf(tp) or tp == 0):
                    request["tp"] = tp
            except (TypeError, ValueError):
                pass
        
        # Log request details for debugging
        sl_str = f"{sl:.2f}" if sl is not None else "None"
        tp_str = f"{tp:.2f}" if tp is not None else "None"
        self.logger.debug(
            f"Pending order request: {order_type} {volume} {symbol} @ {price:.2f}, "
            f"SL={sl_str}, TP={tp_str}, Bid={current_bid:.2f}, Ask={current_ask:.2f}"
        )
        
        # Send order with retry logic for network errors
        import time as time_module
        result = None
        
        for attempt in range(MAX_RETRIES):
            result = mt5.order_send(request)
            
            if result is None:
                error = mt5.last_error()
                self.logger.error(
                    f"order_send failed for pending order (attempt {attempt + 1}): {error}"
                )
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Success
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                break
            
            # Network/timeout errors - retry with exponential backoff
            if result.retcode in RETRY_ERROR_CODES:
                self.logger.warning(
                    f"Retryable error {result.retcode} for pending order "
                    f"(attempt {attempt + 1}/{MAX_RETRIES})"
                )
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Non-retryable error - exit loop
            break
        
        if result is None:
            sl_str = f"{sl:.2f}" if sl is not None else "None"
            tp_str = f"{tp:.2f}" if tp is not None else "None"
            self.logger.error(
                f"order_send failed for pending order after {MAX_RETRIES} attempts, "
                f"Request: {order_type} {volume} {symbol} @ {price:.2f}, SL={sl_str}, TP={tp_str}"
            )
            return None
        
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            sl_str = f"{sl:.2f}" if sl is not None else "None"
            tp_str = f"{tp:.2f}" if tp is not None else "None"
            self.logger.error(
                f"Pending order failed: retcode={result.retcode}, comment='{result.comment}', "
                f"Request: {order_type} {volume} {symbol} @ {price:.2f}, SL={sl_str}, TP={tp_str}, "
                f"Bid={current_bid:.2f}, Ask={current_ask:.2f}"
            )
            return None
        
        self.logger.info(
            f"Pending order placed: {order_type} {volume} {symbol} @ {price:.2f}, "
            f"Ticket: {result.order}"
        )
        
        return {
            'ticket': result.order,
            'volume': volume,
            'price': price,
            'sl': sl,
            'tp': tp,
            'type': order_type,
            'comment': comment
        }
    
    def modify_order(self, ticket, new_price=None, new_sl=None, new_tp=None):
        """
        Modify an existing order or position with auto-fix for invalid stops
        
        ticket: order/position ticket
        new_price: new pending order price (for pending orders only)
        new_sl: new stop loss price
        new_tp: new take profit price
        Returns: True if successful
        """
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return False
        
        # Get order or position info
        position = mt5.positions_get(ticket=ticket)
        order = mt5.orders_get(ticket=ticket)
        
        if position:
            # Modify position SL/TP
            position = position[0]
            
            # Get current price
            tick = mt5.symbol_info_tick(position.symbol)
            if tick is None:
                self.logger.error(f"Cannot get tick for {position.symbol}")
                return False
            
            current_price = tick.bid if position.type == mt5.ORDER_TYPE_BUY else tick.ask
            position_type = 'BUY' if position.type == mt5.ORDER_TYPE_BUY else 'SELL'
            
            # Get minimum distance with spread protection
            min_distance_pips = self.get_symbol_min_distance(position.symbol)
            min_distance = min_distance_pips * 0.01  # Convert pips to price for gold
            
            # Calculate current spread for additional protection
            current_spread = abs(tick.ask - tick.bid)
            
            # Add buffer (50%) + spread×3 for high volatility (consistent with place_order)
            safe_min_distance = max(min_distance * 1.5, current_spread * 3, 0.15)  # At least 15 pips
            
            # AUTO-FIX SL if on wrong side or too close
            adjusted_sl = new_sl
            existing_sl = position.sl  # Current SL in MT5 (for monotonicity guard)
            if new_sl is not None:
                if position_type == 'BUY':
                    # For BUY, SL MUST be below current price
                    if new_sl >= current_price:
                        # SL is on wrong side — auto-fix to safe distance below price
                        adjusted_sl = current_price - safe_min_distance
                        self.logger.warning(
                            f"Auto-fixed BUY SL from wrong side: {new_sl:.2f} -> {adjusted_sl:.2f} "
                            f"(price={current_price:.2f}, was {new_sl - current_price:.2f} above)"
                        )
                    elif new_sl > current_price - safe_min_distance:
                        # SL is too close — adjust to safe minimum distance
                        adjusted_sl = current_price - safe_min_distance
                        self.logger.info(
                            f"Adjusting BUY SL to safe distance: {new_sl:.2f} -> {adjusted_sl:.2f}"
                        )
                    else:
                        adjusted_sl = new_sl
                    
                    # =========================================================
                    # MONOTONICITY GUARD: Never move BUY SL backwards (down)
                    # If existing SL > 0 and adjusted_sl would be LOWER, reject
                    # This prevents auto-fix from reversing a trailed SL
                    # =========================================================
                    if existing_sl > 0 and adjusted_sl < existing_sl:
                        self.logger.warning(
                            f"MONOTONICITY GUARD: BUY #{ticket} SL would move backwards "
                            f"{existing_sl:.2f} -> {adjusted_sl:.2f}, keeping existing SL"
                        )
                        adjusted_sl = existing_sl
                
                else:
                    # For SELL, SL MUST be above current price
                    if new_sl <= current_price:
                        # SL is on wrong side — auto-fix to safe distance above price
                        adjusted_sl = current_price + safe_min_distance
                        self.logger.warning(
                            f"Auto-fixed SELL SL from wrong side: {new_sl:.2f} -> {adjusted_sl:.2f} "
                            f"(price={current_price:.2f}, was {current_price - new_sl:.2f} below)"
                        )
                    elif new_sl < current_price + safe_min_distance:
                        # SL is too close — adjust to safe minimum distance
                        adjusted_sl = current_price + safe_min_distance
                        self.logger.info(
                            f"Adjusting SELL SL to safe distance: {new_sl:.2f} -> {adjusted_sl:.2f}"
                        )
                    else:
                        adjusted_sl = new_sl
                    
                    # =========================================================
                    # MONOTONICITY GUARD: Never move SELL SL backwards (up)
                    # If existing SL > 0 and adjusted_sl would be HIGHER, reject
                    # =========================================================
                    if existing_sl > 0 and adjusted_sl > existing_sl:
                        self.logger.warning(
                            f"MONOTONICITY GUARD: SELL #{ticket} SL would move backwards "
                            f"{existing_sl:.2f} -> {adjusted_sl:.2f}, keeping existing SL"
                        )
                        adjusted_sl = existing_sl
            
            # AUTO-FIX TP if too close
            adjusted_tp = new_tp
            if new_tp is not None:
                tp_distance = abs(current_price - new_tp)
                if tp_distance < safe_min_distance:
                    if position_type == 'BUY':
                        adjusted_tp = current_price + safe_min_distance
                    else:
                        adjusted_tp = current_price - safe_min_distance
                    self.logger.info(
                        f"Auto-fixed TP: {new_tp:.2f} -> {adjusted_tp:.2f} "
                        f"(min distance {min_distance_pips:.1f} pips)"
                    )
            
            # Calculate final SL/TP values
            final_sl = adjusted_sl if adjusted_sl is not None else position.sl
            final_tp = adjusted_tp if adjusted_tp is not None else position.tp
            
            # =====================================================================
            # FINAL SAFETY CHECK: Prevent SL on wrong side of current price
            # BUY: SL must be BELOW current price (otherwise instant stop-out)
            # SELL: SL must be ABOVE current price (otherwise instant stop-out)
            # This should rarely trigger now since auto-fix handles it above,
            # but kept as a last-resort safety net.
            # =====================================================================
            if final_sl is not None and final_sl > 0:
                if position_type == 'BUY' and final_sl >= current_price:
                    # Last resort: force SL to safe distance below price
                    candidate_sl = current_price - safe_min_distance
                    # But NEVER below existing SL (monotonicity)
                    if existing_sl > 0 and candidate_sl < existing_sl:
                        self.logger.warning(
                            f"LAST-RESORT BLOCKED: BUY #{ticket} would reverse SL "
                            f"{existing_sl:.2f} -> {candidate_sl:.2f}, skipping modify"
                        )
                        return True  # Don't modify — existing SL is better
                    final_sl = candidate_sl
                    self.logger.warning(
                        f"LAST-RESORT FIX: BUY #{ticket} SL forced to {final_sl:.2f} "
                        f"(was >= price={current_price:.2f})"
                    )
                elif position_type == 'SELL' and final_sl <= current_price:
                    # Last resort: force SL to safe distance above price
                    candidate_sl = current_price + safe_min_distance
                    # But NEVER above existing SL (monotonicity)
                    if existing_sl > 0 and candidate_sl > existing_sl:
                        self.logger.warning(
                            f"LAST-RESORT BLOCKED: SELL #{ticket} would reverse SL "
                            f"{existing_sl:.2f} -> {candidate_sl:.2f}, skipping modify"
                        )
                        return True  # Don't modify — existing SL is better
                    final_sl = candidate_sl
                    self.logger.warning(
                        f"LAST-RESORT FIX: SELL #{ticket} SL forced to {final_sl:.2f} "
                        f"(was <= price={current_price:.2f})"
                    )
            
            # Check if modification is actually needed (Error 10025 prevention)
            if abs(position.sl - final_sl) < 0.001 and abs(position.tp - final_tp) < 0.001:
                self.logger.debug(f"No modification needed for {ticket} - SL/TP unchanged")
                return True  # Consider it successful
            
            request = {
                "action": mt5.TRADE_ACTION_SLTP,
                "symbol": position.symbol,
                "position": ticket,
                "sl": final_sl,
                "tp": final_tp,
                "magic": self.magic
            }
            
        elif order:
            # Modify pending order
            order = order[0]
            
            request = {
                "action": mt5.TRADE_ACTION_MODIFY,
                "order": ticket,
                "price": new_price if new_price is not None else order.price_open,
                "sl": new_sl if new_sl is not None else order.sl,
                "tp": new_tp if new_tp is not None else order.tp,
                "type_time": mt5.ORDER_TIME_GTC,
            }
        else:
            self.logger.error(f"Order/position {ticket} not found")
            return False
        
        # Send modification with retry logic for network/requote errors
        import time as time_module
        result = None
        
        for attempt in range(MAX_RETRIES):
            result = mt5.order_send(request)
            
            if result is None:
                self.logger.error(f"Modification failed: order_send returned None (attempt {attempt + 1})")
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Success
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                break
            
            # Error 10025 (No changes) - already same values, treat as success
            if result.retcode == 10025:
                self.logger.debug(f"Modification skipped for {ticket} - no changes needed (10025)")
                return True
            
            # Error 10016 (Invalid stops) - don't retry
            if result.retcode == 10016:
                self.logger.warning(
                    f"Error 10016 (Invalid stops) for ticket {ticket}. "
                    f"Current price may have moved. Will skip this modification."
                )
                return False
            
            # Error 10036 (Requote) - refresh price and retry
            if result.retcode == 10036:
                self.logger.warning(f"Requote on modify for ticket {ticket}, refreshing and retrying...")
                # For position modify, we don't need to update price in request
                # Just retry with same request
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY)
                continue
            
            # Network/timeout errors - retry with exponential backoff
            if result.retcode in RETRY_ERROR_CODES:
                self.logger.warning(
                    f"Retryable error {result.retcode} on modify for ticket {ticket} "
                    f"(attempt {attempt + 1}/{MAX_RETRIES})"
                )
                if attempt < MAX_RETRIES - 1:
                    time_module.sleep(RETRY_BASE_DELAY * (attempt + 1))
                continue
            
            # Non-retryable error
            break
        
        if result is None:
            self.logger.error(f"Modification failed for {ticket} after {MAX_RETRIES} retries")
            return False
        
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            self.logger.error(
                f"Modification failed: retcode={result.retcode}, comment='{result.comment}'"
            )
            return False
        
        self.logger.info(f"Order {ticket} modified successfully")
        return True
    
    def close_order(self, ticket, max_retries=3):
        """
        Close an open position with retry logic
        
        ticket: position ticket
        max_retries: maximum number of retry attempts
        Returns: True if successful
        """
        import time as time_module
        
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return False
        
        # Get position info
        position = mt5.positions_get(ticket=ticket)
        if not position:
            # Position might already be closed (by SL/TP)
            self.logger.warning(f"Position {ticket} not found (may be already closed)")
            return True  # Consider it successful if position doesn't exist
        
        position = position[0]
        
        # List of filling modes to try
        filling_modes = [
            mt5.ORDER_FILLING_IOC,
            mt5.ORDER_FILLING_FOK,
            mt5.ORDER_FILLING_RETURN
        ]
        
        for attempt in range(max_retries):
            # Refresh position info and price on each retry
            position = mt5.positions_get(ticket=ticket)
            if not position:
                # Position closed during retry (by SL/TP or market)
                self.logger.info(f"Position {ticket} was closed during retry")
                return True
            
            position = position[0]
            
            # Get fresh price
            tick = mt5.symbol_info_tick(position.symbol)
            if tick is None:
                self.logger.error(f"Cannot get tick for {position.symbol}")
                time_module.sleep(0.5)
                continue
            
            # Determine close type and price
            if position.type == mt5.ORDER_TYPE_BUY:
                close_type = mt5.ORDER_TYPE_SELL
                close_price = tick.bid
            else:
                close_type = mt5.ORDER_TYPE_BUY
                close_price = tick.ask
            
            # Select filling mode for this attempt
            filling_mode = filling_modes[attempt % len(filling_modes)]
            
            # Prepare close request
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": position.symbol,
                "volume": position.volume,
                "type": close_type,
                "position": ticket,
                "price": close_price,
                "deviation": 30,  # Increased deviation for better fill
                "magic": self.magic,
                "comment": "Close by bot",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": filling_mode,
            }
            
            # Send close order
            result = mt5.order_send(request)
            
            if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                self.logger.info(f"Position {ticket} closed successfully (attempt {attempt + 1})")
                return True
            
            # Log error and retry
            retcode = result.retcode if result else 'None'
            comment = result.comment if result else 'No result'
            filling_name = {
                mt5.ORDER_FILLING_IOC: 'IOC',
                mt5.ORDER_FILLING_FOK: 'FOK',
                mt5.ORDER_FILLING_RETURN: 'RETURN'
            }.get(filling_mode, 'UNKNOWN')
            
            self.logger.warning(
                f"Close attempt {attempt + 1}/{max_retries} failed: "
                f"retcode={retcode}, comment='{comment}', filling={filling_name}"
            )
            
            # Wait before retry
            if attempt < max_retries - 1:
                time_module.sleep(0.5)
        
        # All retries failed
        self.logger.error(f"Failed to close position {ticket} after {max_retries} attempts")
        return False
    
    def close_position(self, ticket):
        """
        Close an open position (alias for close_order)
        
        ticket: position ticket
        Returns: True if successful
        """
        return self.close_order(ticket)
    
    def cancel_order(self, ticket):
        """
        Cancel a pending order
        
        ticket: pending order ticket
        Returns: True if successful
        """
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return False
        
        # Verify order exists
        order = mt5.orders_get(ticket=ticket)
        if not order:
            self.logger.warning(f"Pending order {ticket} not found (may be already triggered/cancelled)")
            return False
        
        # Prepare cancel request
        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": ticket,
        }
        
        # Send cancel request
        result = mt5.order_send(request)
        
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            self.logger.error(
                f"Cancel failed for order {ticket}: {result.retcode if result else 'None'}"
            )
            return False
        
        self.logger.info(f"Pending order {ticket} cancelled successfully")
        return True
    
    # ========================================
    # MONITORING
    # ========================================
    
    def cancel_all_pending_orders(self, symbol=None):
        """
        Cancel all pending orders (filtered by magic number)
        
        symbol: filter by symbol (optional)
        Returns: number of orders cancelled
        """
        if not self.check_connection():
            self.logger.error("Not connected to MT5")
            return 0
        
        # Get all pending orders
        if symbol:
            orders = mt5.orders_get(symbol=symbol)
        else:
            orders = mt5.orders_get()
        
        if not orders:
            return 0
        
        # Filter by magic number
        bot_orders = [o for o in orders if o.magic == self.magic]
        
        cancelled_count = 0
        for order in bot_orders:
            if self.cancel_order(order.ticket):
                cancelled_count += 1
        
        self.logger.info(f"Cancelled {cancelled_count} pending orders on startup")
        return cancelled_count
    
    def get_positions(self, symbol=None):
        """
        Get all open positions
        
        symbol: filter by symbol (optional)
        Returns: list of position dicts
        """
        if not self.check_connection():
            return []
        
        if symbol:
            positions = mt5.positions_get(symbol=symbol)
        else:
            positions = mt5.positions_get()
        
        if positions is None:
            return []
        
        # Filter by magic number
        filtered = [p for p in positions if p.magic == self.magic]
        
        # Convert to dict with more metadata
        result = []
        for pos in filtered:
            result.append({
                'ticket': pos.ticket,
                'symbol': pos.symbol,
                'type': pos.type, # 0 for BUY, 1 for SELL
                'type_name': 'BUY' if pos.type == mt5.ORDER_TYPE_BUY else 'SELL',
                'volume': pos.volume,
                'price_open': pos.price_open,
                'price_current': pos.price_current,
                'sl': pos.sl,
                'tp': pos.tp,
                'profit': pos.profit,
                'comment': pos.comment,
                'magic': pos.magic,
                'time': pos.time, # timestamp
                'identifier': pos.identifier
            })
        
        return result

    def get_manual_positions(self, symbol=None):
        """
        Get all manual positions (positions with magic != bot magic number)
        
        Manual positions are those placed directly from MT5 terminal with magic == 0
        or with a different magic number than the bot's.
        
        symbol: filter by symbol (optional, defaults to bot's symbol)
        Returns: list of position dicts
        """
        if not self.check_connection():
            return []
        
        # Default to bot's symbol if not specified
        target_symbol = symbol or self.symbol
        
        positions = mt5.positions_get(symbol=target_symbol)
        
        if positions is None:
            return []
        
        # Filter manual positions (magic != bot's magic)
        manual_positions = [p for p in positions if p.magic != self.magic]
        
        # Convert to dict with full metadata
        result = []
        for pos in manual_positions:
            result.append({
                'ticket': pos.ticket,
                'symbol': pos.symbol,
                'type': pos.type,
                'type_name': 'BUY' if pos.type == mt5.ORDER_TYPE_BUY else 'SELL',
                'volume': pos.volume,
                'price_open': pos.price_open,
                'price_current': pos.price_current,
                'sl': pos.sl,
                'tp': pos.tp,
                'profit': pos.profit,
                'comment': pos.comment,
                'magic': pos.magic,
                'time': pos.time,
                'identifier': pos.identifier
            })
        
        return result

    def get_manual_positions(self, symbol=None):
        """
        Get all manual positions (positions with magic != bot magic number)
        
        Manual positions are those placed directly from MT5 terminal with magic == 0
        or with a different magic number than the bot's.
        
        symbol: filter by symbol (optional, defaults to bot's symbol)
        Returns: list of position dicts
        """
        if not self.check_connection():
            return []
        
        # Default to bot's symbol if not specified
        target_symbol = symbol or self.symbol
        
        positions = mt5.positions_get(symbol=target_symbol)
        
        if positions is None:
            return []
        
        # Filter manual positions (magic != bot's magic)
        manual_positions = [p for p in positions if p.magic != self.magic]
        
        # Convert to dict with full metadata
        result = []
        for pos in manual_positions:
            result.append({
                'ticket': pos.ticket,
                'symbol': pos.symbol,
                'type': pos.type,
                'type_name': 'BUY' if pos.type == mt5.ORDER_TYPE_BUY else 'SELL',
                'volume': pos.volume,
                'price_open': pos.price_open,
                'price_current': pos.price_current,
                'sl': pos.sl,
                'tp': pos.tp,
                'profit': pos.profit,
                'comment': pos.comment,
                'magic': pos.magic,
                'time': pos.time,
                'identifier': pos.identifier
            })
        
        return result

    def get_deals_by_ticket(self, ticket, days_back=1):
        """
        Get all deals relating to a position ticket
        
        ticket: position ticket
        days_back: how many days of history to search
        Returns: list of deal dicts
        """
        if not self.check_connection():
            return []
            
        from datetime import timedelta
        end_date = datetime.now() + timedelta(days=1)
        start_date = end_date - timedelta(days=days_back)
        
        # Get history deals
        deals = mt5.history_deals_get(start_date, end_date, position=ticket)
        
        if deals is None or len(deals) == 0:
            return []
            
        result = []
        for deal in deals:
            result.append({
                'ticket': deal.ticket,
                'order': deal.order,
                'price': deal.price,
                'volume': deal.volume,
                'profit': deal.profit,
                'commission': deal.commission,
                'swap': deal.swap,
                'type': deal.type, # DEAL_TYPE_BUY or DEAL_TYPE_SELL
                'entry': deal.entry, # DEAL_ENTRY_IN, DEAL_ENTRY_OUT, etc.
                'comment': deal.comment
            })
            
        return result
    
    def get_orders(self, symbol=None):
        """
        Get all pending orders
        
        symbol: filter by symbol (optional)
        Returns: list of order dicts
        """
        if not self.check_connection():
            return []
        
        if symbol:
            orders = mt5.orders_get(symbol=symbol)
        else:
            orders = mt5.orders_get()
        
        if orders is None:
            return []
        
        # Filter by magic number
        filtered = [o for o in orders if o.magic == self.magic]
        
        # Convert to dict
        result = []
        for order in filtered:
            order_type_map = {
                mt5.ORDER_TYPE_BUY_LIMIT: 'BUY_LIMIT',
                mt5.ORDER_TYPE_SELL_LIMIT: 'SELL_LIMIT',
                mt5.ORDER_TYPE_BUY_STOP: 'BUY_STOP',
                mt5.ORDER_TYPE_SELL_STOP: 'SELL_STOP'
            }
            
            result.append({
                'ticket': order.ticket,
                'type': order_type_map.get(order.type, 'UNKNOWN'),
                'volume': order.volume_current,
                'price': order.price_open,
                'sl': order.sl,
                'tp': order.tp,
                'comment': order.comment,
                'timestamp': datetime.fromtimestamp(order.time_setup)
            })
        
        return result
    
    def get_closed_positions_history(self, days_back=1, symbol=None):
        """
        Get closed positions history directly from MT5
        
        This is more accurate than tracking position changes manually.
        Uses MT5's history_deals_get to find all closed trades.
        
        days_back: number of days of history to retrieve
        symbol: filter by symbol (optional)
        Returns: list of closed trade dicts with complete info
        """
        if not self.check_connection():
            return []
        
        from datetime import timedelta
        end_date = datetime.now() + timedelta(days=1)
        start_date = end_date - timedelta(days=days_back)
        
        # Get all deals in date range
        deals = mt5.history_deals_get(start_date, end_date)
        
        if deals is None or len(deals) == 0:
            return []
        
        # Filter by magic number and symbol
        filtered_deals = []
        for deal in deals:
            if deal.magic != self.magic:
                continue
            if symbol and deal.symbol != symbol:
                continue
            # Only include closing deals (DEAL_ENTRY_OUT = 1)
            if deal.entry != 1:  # 1 = DEAL_ENTRY_OUT
                continue
            filtered_deals.append(deal)
        
        # Group deals by position ID to get complete trade info
        # We need to find entry deal + exit deal pairs
        position_deals = {}
        
        # Get all deals including entries to match with exits
        all_deals = mt5.history_deals_get(start_date, end_date)
        if all_deals:
            for deal in all_deals:
                if deal.magic != self.magic:
                    continue
                if symbol and deal.symbol != symbol:
                    continue
                
                pos_id = deal.position_id
                if pos_id not in position_deals:
                    position_deals[pos_id] = {'entries': [], 'exits': []}
                
                if deal.entry == 0:  # DEAL_ENTRY_IN
                    position_deals[pos_id]['entries'].append(deal)
                elif deal.entry == 1:  # DEAL_ENTRY_OUT
                    position_deals[pos_id]['exits'].append(deal)
        
        # Build result list
        result = []
        for pos_id, deals_pair in position_deals.items():
            exit_deals = deals_pair.get('exits', [])
            entry_deals = deals_pair.get('entries', [])
            
            if not exit_deals:
                continue  # Still open or incomplete
            
            # Use the last exit deal as representative
            exit_deal = exit_deals[-1]
            entry_deal = entry_deals[0] if entry_deals else None
            
            # Calculate volume-weighted average entry price from ALL entry deals
            if entry_deals:
                total_volume = sum(d.volume for d in entry_deals)
                if total_volume > 0:
                    entry_price = sum(d.price * d.volume for d in entry_deals) / total_volume
                else:
                    entry_price = entry_deals[0].price
            else:
                entry_price = 0
            
            exit_price = exit_deal.price
            volume = sum(d.volume for d in exit_deals)
            
            # Determine trade type from entry deal
            if entry_deal:
                trade_type = 'BUY' if entry_deal.type == 0 else 'SELL'  # DEAL_TYPE_BUY = 0
            else:
                # Infer from exit deal (opposite)
                trade_type = 'SELL' if exit_deal.type == 0 else 'BUY'
            
            # Calculate profit in pips from weighted average entry
            if trade_type == 'BUY':
                profit_pips = (exit_price - entry_price) * 100  # XAUUSD: 1 pip = 0.01
            else:
                profit_pips = (entry_price - exit_price) * 100
            
            # Sum profit from ALL exit deals
            total_profit = sum(d.profit + d.commission + d.swap for d in exit_deals)
            
            # Determine outcome
            if total_profit > 0.5:
                outcome = 'WIN'
            elif total_profit < -0.5:
                outcome = 'LOSS'
            else:
                outcome = 'BREAKEVEN'
            
            # Entry and exit times
            entry_time = datetime.fromtimestamp(entry_deal.time) if entry_deal else None
            exit_time = datetime.fromtimestamp(exit_deal.time)
            
            # Hold time in minutes
            hold_time_minutes = 0
            if entry_time:
                hold_time_minutes = (exit_time - entry_time).total_seconds() / 60
            
            result.append({
                'position_id': pos_id,
                'ticket': pos_id,  # Use position_id as ticket (matches pos.ticket from get_positions)
                'deal_order_ticket': exit_deal.order,  # Keep deal order ticket for reference
                'symbol': exit_deal.symbol,
                'type': trade_type,
                'volume': volume,
                'entry_price': entry_price,
                'exit_price': exit_price,
                'profit_usd': total_profit,
                'profit_pips': round(profit_pips, 1),
                'commission': exit_deal.commission,
                'swap': exit_deal.swap,
                'outcome': outcome,
                'entry_time': entry_time.isoformat() if entry_time else None,
                'exit_time': exit_time.isoformat(),
                'hold_time_minutes': round(hold_time_minutes, 2),
                'comment': exit_deal.comment,
                'magic': exit_deal.magic
            })
        
        # Sort by exit time (newest first)
        result.sort(key=lambda x: x['exit_time'], reverse=True)
        
        self.logger.debug(f"Retrieved {len(result)} closed positions from MT5 history")
        return result
    
    def sync_trade_history_from_mt5(self, trade_logger, days_back=7,
                                      current_regime='NOT_SPECIFIED',
                                      current_session='NOT_SPECIFIED'):
        """
        Sync trade history logger with MT5 history
        
        This corrects any discrepancies between logged trades and actual MT5 history.
        
        trade_logger: TradeHistoryLogger instance
        days_back: how many days of history to sync
        current_regime: current market regime (for trades without metadata)
        current_session: current trading session (for trades without metadata)
        Returns: dict with sync stats
        """
        self.logger.info(f"Syncing trade history from MT5 (last {days_back} days)...")
        
        # Get MT5 history
        mt5_history = self.get_closed_positions_history(days_back=days_back, symbol=config.SYMBOL)
        
        if not mt5_history:
            self.logger.info("No closed positions found in MT5 history")
            return {'synced': 0, 'added': 0, 'updated': 0}
        
        # Use the logger's full dedup sets directly instead of loading a limited window
        added = 0
        updated = 0

        for mt5_trade in mt5_history:
            pos_id = str(mt5_trade.get('position_id', ''))
            ticket = str(mt5_trade.get('ticket', ''))

            # Skip if already tracked by position_id or ticket
            if pos_id and pos_id != '0' and pos_id in trade_logger._logged_position_ids:
                continue
            if ticket and ticket != '0' and ticket in trade_logger._logged_tickets:
                continue

            mapped_trade = map_mt5_history_trade(
                mt5_trade,
                default_regime=current_regime,
                default_session=current_session,
            )

            try:
                trade_logger.log_trade(mapped_trade)
                added += 1
            except Exception as e:
                self.logger.warning(f"Failed to add trade {pos_id}: {e}")

        self.logger.info(f"Trade history sync complete: {added} added, {updated} updated")
        return {'synced': len(mt5_history), 'added': added, 'updated': updated}

    def get_account_info(self):
        """
        Get account information
        
        Returns: dict with account info
        """
        if not self.check_connection():
            return {}
        
        account = mt5.account_info()
        if account is None:
            return {}
        
        return {
            'balance': account.balance,
            'equity': account.equity,
            'margin': account.margin,
            'free_margin': account.margin_free,
            'profit': account.profit,
            'leverage': account.leverage
        }
    
    def __del__(self):
        """Cleanup on destruction"""
        self.disconnect()


class ManualOrderProtector:
    """
    Protects manual orders placed from MT5 terminal.
    
    Automatically adds SL/TP, applies breakeven, and trailing stops
    to positions with magic != bot's magic number.
    """
    
    def __init__(self, executor):
        self.executor = executor
        self.logger = logger
        
        # Track protected positions to avoid spam logging
        self._protected_positions = {}  # {ticket: {'sl_added': bool, 'last_be_check': profit, ...}}
        
        # Protection parameters (can be made configurable)
        self.default_sl_pips = 50
        self.default_tp_pips = 100
        self.breakeven_trigger_pips = 10
        self.breakeven_lock_pips = 5
        
        # Trailing stop parameters (multi-step like TF)
        self.trailing_activation_pips = 15
        self.trailing_step1_pips = 15  # Activate at +15 pips
        self.trailing_step1_distance = 10  # Trail at -10 pips from price
        self.trailing_step2_pips = 40  # Activate at +40 pips
        self.trailing_step2_distance = 8   # Trail at -8 pips from price
        self.trailing_step3_pips = 80  # Activate at +80 pips
        self.trailing_step3_distance = 5   # Trail at -5 pips from price
    
    def protect_positions(self, current_price):
        """
        Main entry point - protect all manual positions.
        
        current_price: current market price
        """
        manual_positions = self.executor.get_manual_positions()
        
        if not manual_positions:
            return
        
        for pos in manual_positions:
            try:
                # Add missing SL/TP
                self._add_missing_sl_tp(pos, current_price)
                
                # Apply breakeven
                self._apply_breakeven(pos, current_price)
                
                # Apply trailing stop
                self._apply_trailing_stop(pos, current_price)
            except Exception as e:
                self.logger.error(f"Error protecting manual position #{pos['ticket']}: {e}")
    
    def _add_missing_sl_tp(self, pos, current_price):
        """
        Add SL/TP to manual positions that don't have them.
        
        Does NOT override existing SL/TP.
        """
        ticket = pos['ticket']
        
        # Check if we've already added protection to this position
        if ticket in self._protected_positions and self._protected_positions[ticket].get('sl_added'):
            return
        
        # Check if position already has SL and TP
        has_sl = pos['sl'] is not None and pos['sl'] > 0
        has_tp = pos['tp'] is not None and pos['tp'] > 0
        
        if has_sl and has_tp:
            # Already protected, just mark it
            self._protected_positions[ticket] = {'sl_added': True}
            return
        
        # Calculate default SL/TP
        entry_price = pos['price_open']
        is_buy = pos['type'] == 0
        
        new_sl = None
        new_tp = None
        
        if not has_sl:
            # Add default SL
            if is_buy:
                new_sl = entry_price - (self.default_sl_pips * 0.01)
            else:
                new_sl = entry_price + (self.default_sl_pips * 0.01)
        
        if not has_tp:
            # Add default TP
            if is_buy:
                new_tp = entry_price + (self.default_tp_pips * 0.01)
            else:
                new_tp = entry_price - (self.default_tp_pips * 0.01)
        
        # Apply modifications
        if new_sl or new_tp:
            if self.executor.modify_order(ticket, new_sl=new_sl, new_tp=new_tp):
                self.logger.info(
                    f"MANUAL_PROTECTION: Added SL={f'{new_sl:.2f}' if new_sl else 'existing'}, "
                    f"TP={f'{new_tp:.2f}' if new_tp else 'existing'} to manual position #{ticket}"
                )
                self._protected_positions[ticket] = {'sl_added': True}
            else:
                self.logger.warning(f"Failed to add SL/TP to manual position #{ticket}")
    
    def _apply_breakeven(self, pos, current_price):
        """
        Move SL to breakeven when profit reaches threshold.
        """
        ticket = pos['ticket']
        entry_price = pos['price_open']
        current_sl = pos['sl']
        is_buy = pos['type'] == 0
        
        # Calculate profit in pips
        if is_buy:
            profit_pips = (current_price - entry_price) * 100
        else:
            profit_pips = (entry_price - current_price) * 100
        
        # Check if we should apply breakeven
        if profit_pips < self.breakeven_trigger_pips:
            return
        
        # Calculate breakeven SL (entry + lock pips)
        if is_buy:
            breakeven_sl = entry_price + (self.breakeven_lock_pips * 0.01)
        else:
            breakeven_sl = entry_price - (self.breakeven_lock_pips * 0.01)
        
        # Don't move SL backwards (for BUY: don't move down, for SELL: don't move up)
        if current_sl and current_sl > 0:
            if is_buy and breakeven_sl <= current_sl:
                return  # New SL would be worse
            if not is_buy and breakeven_sl >= current_sl:
                return  # New SL would be worse
        
        # Apply breakeven SL
        if self.executor.modify_order(ticket, new_sl=breakeven_sl):
            self.logger.info(
                f"MANUAL_PROTECTION: Moved SL to breakeven for #{ticket} "
                f"(+{profit_pips:.1f} pips) -> SL={breakeven_sl:.2f}"
            )
    
    def _apply_trailing_stop(self, pos, current_price):
        """
        Apply multi-step trailing stop to manual positions.
        
        Similar to TF trailing: tighter trailing as profit increases.
        """
        ticket = pos['ticket']
        entry_price = pos['price_open']
        current_sl = pos['sl']
        is_buy = pos['type'] == 0
        
        # Calculate profit in pips
        if is_buy:
            profit_pips = (current_price - entry_price) * 100
        else:
            profit_pips = (entry_price - current_price) * 100
        
        # Determine trailing distance based on profit level
        trailing_distance = None
        
        if profit_pips >= self.trailing_step3_pips:
            trailing_distance = self.trailing_step3_distance
        elif profit_pips >= self.trailing_step2_pips:
            trailing_distance = self.trailing_step2_distance
        elif profit_pips >= self.trailing_step1_pips:
            trailing_distance = self.trailing_step1_distance
        else:
            return  # Not enough profit to activate trailing
        
        # Calculate new trailing SL
        if is_buy:
            new_sl = current_price - (trailing_distance * 0.01)
        else:
            new_sl = current_price + (trailing_distance * 0.01)
        
        # Don't move SL backwards
        if current_sl and current_sl > 0:
            if is_buy and new_sl <= current_sl:
                return  # New SL would be worse
            if not is_buy and new_sl >= current_sl:
                return  # New SL would be worse
        
        # Apply trailing SL
        if self.executor.modify_order(ticket, new_sl=new_sl):
            self.logger.info(
                f"MANUAL_PROTECTION: Trailing SL for #{ticket} "
                f"(+{profit_pips:.1f} pips, -{trailing_distance}p trail) -> SL={new_sl:.2f}"
            )


# ========================================
# MAIN - Test MT5 executor
# ========================================
if __name__ == "__main__":
    print("Testing MT5 Executor...")
    print("NOTE: This requires MT5 terminal to be running")
    
    executor = MT5Executor()
    
    # Test connection
    print("\n1. Testing connection:")
    if executor.connect():
        print("   ✓ Connected to MT5")
        
        # Get account info
        print("\n2. Getting account info:")
        info = executor.get_account_info()
        for key, value in info.items():
            if isinstance(value, float):
                print(f"   {key}: {value:,.2f}")
            else:
                print(f"   {key}: {value}")
        
        # Get positions
        print("\n3. Getting open positions:")
        positions = executor.get_positions(config.SYMBOL)
        print(f"   Found {len(positions)} positions")
        
        # Get orders
        print("\n4. Getting pending orders:")
        orders = executor.get_orders(config.SYMBOL)
        print(f"   Found {len(orders)} pending orders")
        
        # Disconnect
        executor.disconnect()
        print("\n✓ MT5 Executor tested successfully")
    else:
        print("   ✗ Failed to connect to MT5")
        print("   Make sure MT5 terminal is running")


