import MetaTrader5 as mt5
from loguru import logger
from core.config_manager import config
from core.mt5_connector import MT5Connector
from execution.order_executor import OrderExecutor

class SlTpManager:
    def __init__(self, connector: MT5Connector, executor: OrderExecutor):
        self.connector = connector
        self.executor = executor
        self.symbol = config.mt5.symbol
        self.trailing_mult = config.sl_tp.trailing_stop_atr_multiplier
        self.be_mult = config.sl_tp.breakeven_trigger_atr

    def update_sl_tp(self, current_atr: float, current_tick):
        """
        Iterates through open positions and modifies SL/TP dynamically 
        based on current ATR and trailing/breakeven rules.
        Runs every price update.
        """
        positions = self.executor.get_open_positions()
        if not positions:
            return

        symbol_info = mt5.symbol_info(self.symbol)
        
        for pos in positions:
            # Skip pending limit orders from grid, only handle open positions
            if pos.type not in [mt5.POSITION_TYPE_BUY, mt5.POSITION_TYPE_SELL]:
                continue
                
            # KHÔNG áp dụng Trailing SL hay Breakeven cho Grid Trading (grid dọn dẹp theo cụm)
            if pos.comment and "Grid" in pos.comment:
                continue
                
            entry_price = pos.price_open
            current_sl = pos.sl
            current_profit = pos.profit # MT5 profit is in deposit currency, convert to points for logic
            
            # Approximating profit in points / distance
            if pos.type == mt5.POSITION_TYPE_BUY:
                travel_dist = current_tick.bid - entry_price
                direction = 1
            else:
                travel_dist = entry_price - current_tick.ask
                direction = -1
                
            # Ratio Logic
            trailing_points = current_atr * self.trailing_mult
            be_trigger_points = current_atr * self.be_mult
            
            new_sl = current_sl
            modified = False
            
            # Logic 1: Breakeven
            # If price moved in our favor by `be_trigger_points`, move SL to entry (+ small buffer)
            if travel_dist >= be_trigger_points:
                # Calculate breakeven point considering spread
                spread = (current_tick.ask - current_tick.bid) * 1.5
                be_price = entry_price + (spread * direction)
                
                # Check if current SL is worse than BE price
                if (pos.type == mt5.POSITION_TYPE_BUY and current_sl < be_price) or \
                   (pos.type == mt5.POSITION_TYPE_SELL and (current_sl > be_price or current_sl == 0)):
                    new_sl = be_price
                    modified = True
                    logger.debug(f"Breakeven triggered for Pos {pos.ticket}. Moving SL to {new_sl:.2f}")

            # Logic 2: Trailing Stop
            # After BE, if price continues moving, trail it
            if travel_dist >= be_trigger_points:
                # Calculate trailing level
                trail_level = current_tick.bid - trailing_points if pos.type == mt5.POSITION_TYPE_BUY else current_tick.ask + trailing_points
                
                # Update SL only if new trail level is better than current SL
                if pos.type == mt5.POSITION_TYPE_BUY and trail_level > new_sl:
                    new_sl = trail_level
                    modified = True
                elif pos.type == mt5.POSITION_TYPE_SELL and (trail_level < new_sl or new_sl == 0):
                    new_sl = trail_level
                    modified = True
                    
            if modified:
                # Execute MT5 modify request
                request = {
                    "action": mt5.TRADE_ACTION_SLTP,
                    "symbol": self.symbol,
                    "position": pos.ticket,
                    "sl": float(round(new_sl, symbol_info.digits)),
                    "tp": float(round(pos.tp, symbol_info.digits)), # Keep old TP
                    "magic": self.executor.magic
                }
                res = mt5.order_send(request)
                if not res or res.retcode != mt5.TRADE_RETCODE_DONE:
                    logger.warning(f"Failed to modify SL for Pos {pos.ticket}. Retcode: {res.retcode if res else 'Unknown'}")
                else:
                    logger.info(f"Successfully modified SL for Pos {pos.ticket} to {new_sl:.2f}")
