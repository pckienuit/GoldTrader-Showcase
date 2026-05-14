"""
MS-FQTS Position Manager
Trailing Stop & Breakeven logic driven by Fuzzy confidence + Ensemble Volatility.

Logic:
    1. Breakeven: khi profit >= 1× SL_distance → dời SL về entry + buffer nhỏ
    2. Trailing:  sau khi breakeven, trail SL theo giá với step = f(ensemble_vol, confidence)
       - Confidence cao (Z* mạnh) → trail sát hơn (lock profit nhiều hơn)
       - Confidence thấp         → trail rộng hơn (cho trade thở)

Bot nhận ra lệnh đang mở khi khởi động lại và quản lí ngay mà không cần mở lệnh mới.
"""
import logging

import MetaTrader5 as mt5

import config

logger = logging.getLogger(__name__)


class PositionManager:
    """Manages trailing stop and breakeven for existing open positions."""

    def __init__(self, symbol: str = None, magic: int = None):
        self.symbol = symbol or config.SYMBOL
        self.magic = magic or config.MAGIC_NUMBER

    # ─── Fuzzy-Driven Trail Distance ─────────────────────────────────

    def compute_trail_distance(
        self,
        ensemble_vol: float,
        confidence: float,
        current_price: float,
    ) -> float:
        """
        Trail distance = SL_MULTIPLIER * ensemble_vol * price * trail_factor

        trail_factor scales with confidence:
            - confidence = 1.0 (max, Z* = 0 or 100) → factor = 0.6  (trail sát)
            - confidence = 0.0 (neutral, Z* = 50)   → factor = 1.0  (trail rộng)

        Ensures we don't trail tighter than Exness minimum stop level.
        """
        # Confidence cao → trail sát → factor nhỏ hơn, nhưng không quá sát
        trail_factor = 0.85 - (confidence * 0.35)  # range [0.5, 0.85]
        trail_distance = config.SL_MULTIPLIER * ensemble_vol * current_price * trail_factor

        info = mt5.symbol_info(self.symbol)
        if info and info.trade_stops_level > 0:
            min_distance = info.trade_stops_level * info.point
            trail_distance = max(trail_distance, min_distance)

        return trail_distance

    def compute_breakeven_buffer(
        self,
        sl_distance: float,
        confidence: float,
    ) -> float:
        """
        Buffer khi dời SL về breakeven.
        buffer = 0.2 × sl_distance × (1 + confidence)
        Confidence cao → buffer lớn hơn (lock thêm một chút profit).
        """
        return sl_distance * 0.2 * (1 + confidence)

    # ─── Modify SL ───────────────────────────────────────────────────

    def _modify_sl(self, position, new_sl: float) -> bool:
        """Send SLTP modify request for a position."""
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": self.symbol,
            "position": position.ticket,
            "sl": round(new_sl, mt5.symbol_info(self.symbol).digits),
            "tp": position.tp,
        }

        if config.DRY_RUN:
            logger.info(
                "🧪 DRY RUN modify SL | Ticket=%d | NewSL=%.5f", position.ticket, new_sl
            )
            return True

        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error(
                "SL modify failed | Ticket=%d | NewSL=%.5f | Retcode=%s",
                position.ticket, new_sl,
                result.retcode if result else mt5.last_error(),
            )
            return False

        return True

    # ─── Breakeven ───────────────────────────────────────────────────

    def apply_breakeven(
        self,
        position,
        ensemble_vol: float,
        confidence: float,
    ) -> bool:
        """
        Dời SL về entry + buffer khi lợi nhuận đủ lớn.

        Trigger: current_profit_price >= 1.0 × sl_distance
        Bỏ qua nếu SL đã ở phía lợi nhuận (đã breakeven hoặc trailing rồi).

        Returns:
            True nếu đã modify SL, False nếu không cần / thất bại.
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return False

        info = mt5.symbol_info(self.symbol)
        if info is None:
            return False

        entry = position.price_open
        current_sl = position.sl
        is_buy = position.type == mt5.ORDER_TYPE_BUY

        # SL distance lúc mở lệnh (tính từ entry và SL hiện tại)
        if current_sl == 0:
            # Không có SL → ước lượng từ volatility
            sl_distance = config.SL_MULTIPLIER * ensemble_vol * entry
        else:
            sl_distance = abs(entry - current_sl)

        current_price = tick.bid if is_buy else tick.ask
        profit_distance = (current_price - entry) if is_buy else (entry - current_price)

        # Trigger: profit >= BREAKEVEN_TRIGGER_RATIO × SL distance (default 0.7)
        trigger_ratio = getattr(config, "BREAKEVEN_TRIGGER_RATIO", 0.7)
        if profit_distance < sl_distance * trigger_ratio:
            return False

        buffer = self.compute_breakeven_buffer(sl_distance, confidence)

        new_sl = (entry + buffer) if is_buy else (entry - buffer)

        # Kiểm tra SL chưa ở phía có lợi rồi
        if is_buy and current_sl >= new_sl:
            return False  # đã tốt hơn breakeven
        if not is_buy and current_sl > 0 and current_sl <= new_sl:
            return False

        logger.info(
            "📍 BREAKEVEN | Ticket=%d | Entry=%.5f | Profit=%.2f | SL: %.5f → %.5f",
            position.ticket, entry, profit_distance, current_sl, new_sl,
        )
        return self._modify_sl(position, new_sl)

    # ─── Trailing Stop ───────────────────────────────────────────────

    def apply_trailing(
        self,
        position,
        ensemble_vol: float,
        confidence: float,
    ) -> bool:
        """
        Trail SL theo giá khi đã qua breakeven.

        Logic:
            - Tính trail_distance = f(ensemble_vol, confidence)
            - Tính ideal_sl = current_price - trail_distance (BUY)
                           = current_price + trail_distance (SELL)
            - Chỉ dời SL nếu ideal_sl tốt hơn SL hiện tại

        Returns:
            True nếu đã modify SL, False nếu không cần / thất bại.
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            return False

        info = mt5.symbol_info(self.symbol)
        if info is None:
            return False

        entry = position.price_open
        current_sl = position.sl
        is_buy = position.type == mt5.ORDER_TYPE_BUY

        # Chỉ trail khi SL đã vượt qua entry (sau breakeven)
        if current_sl == 0:
            return False
        if is_buy and current_sl <= entry:
            return False
        if not is_buy and current_sl >= entry:
            return False

        current_price = tick.bid if is_buy else tick.ask
        trail_distance = self.compute_trail_distance(ensemble_vol, confidence, current_price)

        ideal_sl = (current_price - trail_distance) if is_buy else (current_price + trail_distance)

        # Chỉ dời SL nếu tốt hơn SL hiện tại
        if is_buy and ideal_sl <= current_sl:
            return False
        if not is_buy and ideal_sl >= current_sl:
            return False

        logger.info(
            "🔒 TRAILING | Ticket=%d | Price=%.5f | Trail=%.5f | SL: %.5f → %.5f",
            position.ticket, current_price, trail_distance, current_sl, ideal_sl,
        )
        return self._modify_sl(position, ideal_sl)

    # ─── Manage All Positions ────────────────────────────────────────

    def manage_all(
        self,
        ensemble_vol: float,
        confidence: float,
    ) -> int:
        """
        Quản lí tất cả vị thế đang mở của bot (theo magic number).

        Thứ tự ưu tiên:
            1. Breakeven trước (nếu chưa breakeven)
            2. Trailing sau (nếu đã breakeven)

        Returns:
            Số vị thế đã được modify.
        """
        positions = mt5.positions_get(symbol=self.symbol)
        if not positions:
            return 0

        bot_positions = [p for p in positions if p.magic == self.magic]
        if not bot_positions:
            return 0

        modified = 0
        for pos in bot_positions:
            is_buy = pos.type == mt5.ORDER_TYPE_BUY
            direction_str = "BUY" if is_buy else "SELL"
            current_profit = pos.profit

            logger.debug(
                "Managing | Ticket=%d | %s | Entry=%.5f | SL=%.5f | Profit=%.2f",
                pos.ticket, direction_str, pos.price_open, pos.sl, current_profit,
            )

            # Try breakeven first
            be_done = self.apply_breakeven(pos, ensemble_vol, confidence)
            if be_done:
                modified += 1
                continue  # re-check trailing next cycle after BE is set

            # Try trailing (only if SL is already past entry)
            trail_done = self.apply_trailing(pos, ensemble_vol, confidence)
            if trail_done:
                modified += 1

        if modified:
            logger.info(
                "Position Manager: modified %d / %d positions (EnsVol=%.6f, Conf=%.2f%%)",
                modified, len(bot_positions), ensemble_vol, confidence * 100,
            )
        else:
            logger.debug("Position Manager: no SL changes needed for %d positions", len(bot_positions))

        return modified
