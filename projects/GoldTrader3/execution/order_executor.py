import MetaTrader5 as mt5
from loguru import logger
from core.config_manager import config
from execution.position_sizer import PositionSizer
from core.mt5_connector import MT5Connector
from strategies.base_strategy import Signal
import time

class OrderExecutor:
    def __init__(self, connector: MT5Connector):
        self.connector = connector
        self.sizer = PositionSizer()
        self.symbol = config.mt5.symbol
        self.magic = config.mt5.magic_number
        self.max_concurrent_trades = config.risk.max_concurrent_trades

    def get_open_positions(self):
        """Get positions managed by this bot."""
        if not self.connector.ensure_connection():
            return []
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return []
        return [p for p in positions if p.magic == self.magic]

    def close_all_positions(self):
        """Emergency close all positions (e.g. Drawdown breach)."""
        positions = self.get_open_positions()
        for pos in positions:
            action = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
            price = mt5.symbol_info_tick(self.symbol).bid if action == mt5.ORDER_TYPE_SELL else mt5.symbol_info_tick(self.symbol).ask
            
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": pos.volume,
                "type": action,
                "position": pos.ticket,
                "price": price,
                "deviation": 20,
                "magic": self.magic,
                "comment": "Force Close ALL",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            result = mt5.order_send(request)
            logger.warning(f"Force Close Position {pos.ticket} -> Result: {result.retcode if result else 'Failed'}")

    def execute_signal(self, signal: Signal) -> bool:
        """Main execution logic for BUY, SELL and GRID_SETUP signals."""
        if not self.connector.ensure_connection():
            return False

        current_positions = self.get_open_positions()
        
        # Don't place standard market orders if at concurrent limit
        if len(current_positions) >= self.max_concurrent_trades and signal.action in ["BUY", "SELL"]:
            logger.info("Max concurrent trades reached. Ignoring signal.")
            return False

        symbol_info = mt5.symbol_info(self.symbol)
        if signal.action == "GRID_SETUP":
            return self._setup_grid(signal, symbol_info)
            
        return self._send_market_order(signal, symbol_info)

    def _setup_grid(self, signal: Signal, symbol_info) -> bool:
        """Places multiple limit orders around current price."""
        levels = config.strategies.grid_trading.max_grid_levels
        points_spacing = signal.sl_points / levels # Recovering spacing points
        tp_points = signal.tp_points
        base_price = signal.price
        
        # Clean existing pending orders that are too far away
        orders = mt5.orders_get(symbol=self.symbol)
        if orders:
            bot_orders = [o for o in orders if o.magic == self.magic]
            
            # Check and delete far orders
            max_allowed_distance = signal.sl_points * 1.5
            for order in bot_orders:
                distance = abs(order.price_open - base_price)
                if distance > max_allowed_distance:
                    logger.info(f"Removing old Grid order {order.ticket} at {order.price_open} (Distance: {distance:.2f} > {max_allowed_distance:.2f})")
                    remove_req = {
                        "action": mt5.TRADE_ACTION_REMOVE,
                        "order": order.ticket,
                        "symbol": self.symbol,
                    }
                    mt5.order_send(remove_req)
                    
            # Refetch remaining orders after deletion
            remaining_orders = mt5.orders_get(symbol=self.symbol)
            if remaining_orders:
                remaining_bot_orders = [o for o in remaining_orders if o.magic == self.magic]
                # Bỏ qua check >= levels//2 ở đây theo yêu cầu user
        
        logger.info(f"Setting up {levels} Grid Levels around {base_price}")
        
        # We start placing levels above and below
        for i in range(1, levels//2 + 1):
            # Buy Limit below
            buy_price = base_price - (points_spacing * i)
            buy_lot = self.sizer.calculate_lot_size(points_spacing, signal.strategy_name)
            if buy_lot > 0:
                req_buy = self._create_pending_request(mt5.ORDER_TYPE_BUY_LIMIT, buy_price, buy_lot, points_spacing, tp_points, symbol_info)
                res = mt5.order_send(req_buy)
                if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                    logger.info(f"Grid BuyLimit placed at {buy_price}")
                else:
                    logger.warning(f"Failed to place Grid BuyLimit at {buy_price} -> {res.retcode if res else 'Err'} ({res.comment if res else ''})")
                
            # Sell Limit above
            sell_price = base_price + (points_spacing * i)
            sell_lot = self.sizer.calculate_lot_size(points_spacing, signal.strategy_name)
            if sell_lot > 0:
                req_sell = self._create_pending_request(mt5.ORDER_TYPE_SELL_LIMIT, sell_price, sell_lot, points_spacing, tp_points, symbol_info)
                res = mt5.order_send(req_sell)
                if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                    logger.info(f"Grid SellLimit placed at {sell_price}")
                else:
                    logger.warning(f"Failed to place Grid SellLimit at {sell_price} -> {res.retcode if res else 'Err'} ({res.comment if res else ''})")
                
        return True

    def _create_pending_request(self, order_type, price, lot, sl_points, tp_points, symbol_info):
        """Helper to create dictionary for Limit orders"""
        tp_price = price + tp_points if order_type == mt5.ORDER_TYPE_BUY_LIMIT else price - tp_points
        sl_price = price - sl_points if order_type == mt5.ORDER_TYPE_BUY_LIMIT else price + sl_points
        
        return {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": self.symbol,
            "volume": float(lot),
            "type": order_type,
            "price": float(round(price, symbol_info.digits)),
            "sl": float(round(sl_price, symbol_info.digits)),
            "tp": float(round(tp_price, symbol_info.digits)),
            "deviation": 20,
            "magic": self.magic,
            "comment": "Grid Bot",
            "type_time": mt5.ORDER_TIME_GTC,
        }


    def _send_market_order(self, signal: Signal, symbol_info) -> bool:
        """Send a standard BUY/SELL market order."""
        lot_size = self.sizer.calculate_lot_size(signal.sl_points, signal.strategy_name)
        if lot_size <= 0:
            logger.warning("Lot size calculated to 0 or DD breach. Halting execution.")
            return False

        # Prepare request
        action = mt5.ORDER_TYPE_BUY if signal.action == "BUY" else mt5.ORDER_TYPE_SELL
        price = symbol_info.ask if action == mt5.ORDER_TYPE_BUY else symbol_info.bid
        
        # Standard SL/TP calculated from price
        sl_price = price - signal.sl_points if action == mt5.ORDER_TYPE_BUY else price + signal.sl_points
        tp_price = price + signal.tp_points if action == mt5.ORDER_TYPE_BUY else price - signal.tp_points
        
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": lot_size,
            "type": action,
            "price": price,
            "sl": float(round(sl_price, symbol_info.digits)),
            "tp": float(round(tp_price, symbol_info.digits)),
            "deviation": 20, # Exness Spread/Slippage protection
            "magic": self.magic,
            "comment": f"{signal.strategy_name}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        
        # Exponential Backoff Retry (Max 3 attempts) for Requotes/OffQuotes
        for attempt in range(3):
            result = mt5.order_send(request)
            if result is None:
                logger.error(f"Order send failed completely: err_{mt5.last_error()}")
                time.sleep(1)
                continue
                
            if result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(f"Order Executed! Ticket: {result.order}, Lot: {lot_size}, SL: {sl_price:.2f}, TP: {tp_price:.2f}")
                return True
            else:
                logger.warning(f"Order Rejected: {result.retcode}. Attempt {attempt+1}/3")
                # Update price incase of requote
                price = mt5.symbol_info_tick(self.symbol).ask if action == mt5.ORDER_TYPE_BUY else mt5.symbol_info_tick(self.symbol).bid
                request['price'] = price
                time.sleep(0.5)
                
        logger.error("Failed to execute order after 3 attempts.")
        return False
