"""
MS-FQTS MT5 Execution Layer
Handles order execution, position management, and expiration defense.
"""
import logging
from datetime import datetime, timedelta

import MetaTrader5 as mt5

import config

logger = logging.getLogger(__name__)


class MT5Execution:
    """Handles all MT5 order execution and position management."""

    def __init__(self, symbol: str = None, magic: int = None):
        self.symbol = symbol or config.SYMBOL
        self.magic = magic or config.MAGIC_NUMBER

    # ─── Expiration Defense ──────────────────────────────────────────

    def check_expiration(self, warning_days: int = None) -> bool:
        """
        Check if within N days of contract expiration.
        For CFD symbols like XAUUSDm, there's no physical delivery risk.
        Still checks symbol expiration_time if available.

        Returns:
            True if near expiry (should force close), False if safe.
        """
        days = warning_days or config.EXPIRY_WARNING_DAYS
        info = mt5.symbol_info(self.symbol)
        if info is None:
            logger.warning("Cannot check expiration: symbol_info unavailable")
            return False

        exp_time = info.expiration_time
        if exp_time == 0:
            return False

        exp_date = datetime.fromtimestamp(exp_time)
        now = datetime.now()
        days_until = (exp_date - now).days

        if days_until <= days:
            logger.warning(
                "⚠️ EXPIRATION WARNING: %s expires in %d days (%s). Force closing positions!",
                self.symbol, days_until, exp_date.strftime("%Y-%m-%d"),
            )
            return True

        return False

    # ─── Position Management ─────────────────────────────────────────

    def get_positions(self) -> list:
        """Get all open positions for this magic number and symbol."""
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return []

        filtered = [p for p in positions if p.magic == self.magic]
        return filtered

    def get_position_direction(self) -> str:
        """Get current position direction: 'LONG', 'SHORT', or 'FLAT'."""
        positions = self.get_positions()
        if not positions:
            return "FLAT"

        net_volume = sum(
            p.volume if p.type == mt5.ORDER_TYPE_BUY else -p.volume
            for p in positions
        )

        if net_volume > 0:
            return "LONG"
        elif net_volume < 0:
            return "SHORT"
        return "FLAT"

    # ─── Close Operations ────────────────────────────────────────────

    def close_position(self, position) -> bool:
        """Close a specific position by ticket."""
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            logger.error("Cannot get tick for closing position %d", position.ticket)
            return False

        if position.type == mt5.ORDER_TYPE_BUY:
            order_type = mt5.ORDER_TYPE_SELL
            price = tick.bid
        else:
            order_type = mt5.ORDER_TYPE_BUY
            price = tick.ask

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": position.volume,
            "type": order_type,
            "position": position.ticket,
            "price": price,
            "deviation": 20,
            "magic": self.magic,
            "comment": "MS-FQTS Close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result is None:
            logger.error("Close order_send returned None: %s", mt5.last_error())
            return False

        if result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error(
                "Close failed | Ticket=%d | Retcode=%d | Comment=%s",
                position.ticket, result.retcode, result.comment,
            )
            return False

        logger.info(
            "✅ Closed position | Ticket=%d | Volume=%.2f | Profit=%.2f",
            position.ticket, position.volume, position.profit,
        )
        return True

    def close_all_positions(self) -> int:
        """Close all positions for this magic. Returns count of closed."""
        positions = self.get_positions()
        if not positions:
            logger.info("No positions to close")
            return 0

        closed = 0
        for pos in positions:
            if self.close_position(pos):
                closed += 1

        logger.info("Closed %d / %d positions", closed, len(positions))
        return closed

    def close_opposing_positions(self, new_direction: str) -> int:
        """Close positions that oppose the new direction."""
        positions = self.get_positions()
        closed = 0

        for pos in positions:
            pos_dir = "LONG" if pos.type == mt5.ORDER_TYPE_BUY else "SHORT"
            if pos_dir != new_direction:
                if self.close_position(pos):
                    closed += 1

        if closed > 0:
            logger.info("Closed %d opposing positions before %s entry", closed, new_direction)
        return closed

    # ─── Order Execution ─────────────────────────────────────────────

    def send_order(
        self,
        order_type: int,
        lot: float,
        sl_distance: float,
        tp_distance: float,
    ) -> object:
        """
        Send a market order with SL and TP.

        Args:
            order_type: mt5.ORDER_TYPE_BUY or mt5.ORDER_TYPE_SELL
            lot: Position size
            sl_distance: SL distance in price
            tp_distance: TP distance in price

        Returns:
            mt5.OrderSendResult or None
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            logger.error("Cannot get tick for %s: %s", self.symbol, mt5.last_error())
            return None

        if order_type == mt5.ORDER_TYPE_BUY:
            price = tick.ask
            sl = round(price - sl_distance, mt5.symbol_info(self.symbol).digits)
            tp = round(price + tp_distance, mt5.symbol_info(self.symbol).digits)
        else:
            price = tick.bid
            sl = round(price + sl_distance, mt5.symbol_info(self.symbol).digits)
            tp = round(price - tp_distance, mt5.symbol_info(self.symbol).digits)

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": lot,
            "type": order_type,
            "price": price,
            "sl": sl,
            "tp": tp,
            "deviation": 20,
            "magic": self.magic,
            "comment": "MS-FQTS",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        if config.DRY_RUN:
            logger.info(
                "🧪 DRY RUN | %s %.2f lots @ %.2f | SL=%.2f | TP=%.2f",
                "BUY" if order_type == mt5.ORDER_TYPE_BUY else "SELL",
                lot, price, sl, tp,
            )
            return None

        result = mt5.order_send(request)
        if result is None:
            logger.error("order_send returned None: %s", mt5.last_error())
            return None

        if result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error(
                "❌ Order failed | %s %.2f @ %.2f | Retcode=%d | %s",
                "BUY" if order_type == mt5.ORDER_TYPE_BUY else "SELL",
                lot, price, result.retcode, result.comment,
            )
            return result

        logger.info(
            "✅ Order executed | %s %.2f @ %.2f | SL=%.2f | TP=%.2f | Ticket=%d",
            "BUY" if order_type == mt5.ORDER_TYPE_BUY else "SELL",
            lot, price, sl, tp, result.order,
        )
        return result

    # ─── Signal Execution ────────────────────────────────────────────

    def execute_signal(
        self,
        direction: str,
        lot: float,
        sl_distance: float,
        tp_distance: float,
    ) -> object:
        """
        Execute a trading signal: close opposing positions, then open new.

        Args:
            direction: 'LONG', 'SHORT', or 'FLAT'
            lot: Position size
            sl_distance: SL in price
            tp_distance: TP in price
        """
        if direction == "FLAT":
            current = self.get_position_direction()
            if current != "FLAT":
                logger.info("Signal=FLAT, closing all positions")
                self.close_all_positions()
            else:
                logger.info("Signal=FLAT, no positions to close")
            return None

        if lot <= 0:
            logger.warning("Cannot execute %s: lot size is 0", direction)
            return None

        current_dir = self.get_position_direction()
        if current_dir == direction:
            logger.info("Already %s, skipping duplicate entry", direction)
            return None

        self.close_opposing_positions(direction)

        if direction == "LONG":
            return self.send_order(mt5.ORDER_TYPE_BUY, lot, sl_distance, tp_distance)
        elif direction == "SHORT":
            return self.send_order(mt5.ORDER_TYPE_SELL, lot, sl_distance, tp_distance)

        return None
