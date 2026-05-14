"""
MT5Execution — Market order placement and position management.

All MT5 calls go through rate_limited_mt5_call().
DRY_RUN mode: logs orders but never sends to broker.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from config import (
    SYMBOL, DRY_RUN,
    MT5_MIN_REQUEST_INTERVAL_MS, MT5_CALL_TIMEOUT_S,
)
from account_adapter import AccountAdapter
from utils import rate_limited_mt5_call

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover
    mt5 = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrderResult:
    success: bool
    ticket: int         # 0 if failed / dry run without ticket
    message: str
    dry_run: bool = False


class MT5Execution:
    """
    Sends market orders and modifies SL/TP on existing positions.
    Rate-limited per Exness ToS (100ms min between requests).
    """

    def __init__(self, adapter: AccountAdapter, symbol: str = SYMBOL):
        self.adapter = adapter
        self.symbol  = symbol

    def open_market(
        self,
        direction: str,   # "LONG" or "SHORT"
        lot: float,
        sl_price: float,
        tp_price: float,
        comment: str = "GT5",
    ) -> OrderResult:
        """
        Send a market order.
        Returns OrderResult. Success=False means order rejected.
        """
        if lot <= 0:
            return OrderResult(False, 0, "SKIP: lot=0", dry_run=DRY_RUN)

        order_type = mt5.ORDER_TYPE_BUY if direction == "LONG" else mt5.ORDER_TYPE_SELL
        sl = self.adapter.normalize_price(sl_price)
        tp = self.adapter.normalize_price(tp_price)

        request = {
            "action":   mt5.TRADE_ACTION_DEAL,
            "symbol":   self.symbol,
            "volume":   lot,
            "type":     order_type,
            "sl":       sl,
            "tp":       tp,
            "deviation": 10,
            "magic":    202501,
            "comment":  comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        if DRY_RUN:
            logger.info(
                "DRY_RUN: %s %s lot=%.2f sl=%.2f tp=%.2f",
                direction, self.symbol, lot, sl, tp,
            )
            return OrderResult(True, 0, "DRY_RUN", dry_run=True)

        result = rate_limited_mt5_call(
            mt5.order_send, request,
            min_interval_ms=MT5_MIN_REQUEST_INTERVAL_MS,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )

        if result is None:
            return OrderResult(False, 0, "order_send timeout/error")

        if result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(
                "ORDER OPENED: ticket=%d %s %s lot=%.2f sl=%.2f tp=%.2f",
                result.order, direction, self.symbol, lot, sl, tp,
            )
            return OrderResult(True, result.order, "OK")

        msg = f"retcode={result.retcode} comment={result.comment}"
        logger.error("ORDER FAILED: %s", msg)
        return OrderResult(False, 0, msg)

    def modify_sl(self, ticket: int, new_sl: float) -> bool:
        """Modify stop-loss on an open position. Returns True on success."""
        new_sl = self.adapter.normalize_price(new_sl)

        if DRY_RUN:
            logger.debug("DRY_RUN: MODIFY SL ticket=%d sl=%.2f", ticket, new_sl)
            return True

        request = {
            "action":   mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "sl":       new_sl,
        }

        result = rate_limited_mt5_call(
            mt5.order_send, request,
            min_interval_ms=MT5_MIN_REQUEST_INTERVAL_MS,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )

        if result is None:
            logger.error("MODIFY SL timeout: ticket=%d", ticket)
            return False

        if result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.debug("MODIFY SL OK: ticket=%d sl=%.2f", ticket, new_sl)
            return True

        logger.error(
            "MODIFY SL FAILED: ticket=%d retcode=%d", ticket, result.retcode
        )
        return False

    def close_position(self, ticket: int, lot: float, direction: str) -> bool:
        """
        Close an open position by opposite market order.
        direction: original direction ("LONG"→ sell to close, "SHORT"→ buy to close).
        """
        close_type = mt5.ORDER_TYPE_SELL if direction == "LONG" else mt5.ORDER_TYPE_BUY

        if DRY_RUN:
            logger.info("DRY_RUN: CLOSE ticket=%d lot=%.2f", ticket, lot)
            return True

        request = {
            "action":   mt5.TRADE_ACTION_DEAL,
            "position": ticket,
            "symbol":   self.symbol,
            "volume":   lot,
            "type":     close_type,
            "deviation": 20,
            "magic":    202501,
            "comment":  "GT5-CLOSE",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = rate_limited_mt5_call(
            mt5.order_send, request,
            min_interval_ms=MT5_MIN_REQUEST_INTERVAL_MS,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )

        if result is None:
            logger.error("CLOSE timeout: ticket=%d", ticket)
            return False

        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        if not ok:
            logger.error("CLOSE FAILED: ticket=%d retcode=%d", ticket, result.retcode)
        return ok

    def get_open_positions(self) -> list:
        """Return list of open positions for this symbol. Empty on error."""
        positions = rate_limited_mt5_call(
            mt5.positions_get,
            symbol=self.symbol,
            min_interval_ms=MT5_MIN_REQUEST_INTERVAL_MS,
            timeout=MT5_CALL_TIMEOUT_S,
            default=None,
        )
        return list(positions) if positions else []
