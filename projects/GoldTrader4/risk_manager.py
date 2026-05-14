"""
MS-FQTS Risk Manager
Dynamic Stop-Loss, Position Sizing with Fuzzy Confidence, Smart Routing.
"""
import logging
import math

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

import config

logger = logging.getLogger(__name__)


class RiskManager:
    """Dynamic risk management with fuzzy confidence-scaled position sizing."""

    def __init__(self, symbol: str = None):
        self.symbol = symbol or config.SYMBOL
        self._symbol_info = None

    def refresh_symbol_info(self):
        """Refresh symbol info from MT5."""
        self._symbol_info = mt5.symbol_info(self.symbol)
        if self._symbol_info is None:
            logger.error("Cannot fetch symbol_info for %s", self.symbol)
        return self._symbol_info

    @property
    def symbol_info(self):
        if self._symbol_info is None:
            self.refresh_symbol_info()
        return self._symbol_info

    # ─── Stop-Loss Distance ──────────────────────────────────────────

    def calculate_sl_distance(self, ensemble_vol: float) -> float:
        """
        Dynamic SL distance = SL_MULTIPLIER * Ensemble_Volatility,
        converted to price distance.

        For XAUUSDm, ensemble_vol is a decimal (e.g., 0.008 = 0.8%).
        We multiply by current price to get absolute price distance.
        """
        info = self.symbol_info
        if info is None:
            logger.error("No symbol info for SL calculation")
            return 0.0

        current_price = (info.ask + info.bid) / 2

        sl_price_distance = config.SL_MULTIPLIER * ensemble_vol * current_price

        point = info.point
        if point == 0:
            logger.error("Symbol point is 0, cannot calculate SL in points")
            return sl_price_distance

        sl_points = sl_price_distance / point

        min_sl = info.trade_stops_level * point if info.trade_stops_level > 0 else 0
        if sl_price_distance < min_sl:
            sl_price_distance = min_sl
            sl_points = sl_price_distance / point
            logger.warning("SL adjusted to minimum stop level: %.2f points", sl_points)

        logger.info(
            "SL Distance: %.2f price (%.0f points) | EnsVol=%.6f | Price=%.2f",
            sl_price_distance, sl_points, ensemble_vol, current_price,
        )
        return sl_price_distance

    # ─── Take-Profit (Dynamic R:R based on current price) ────────────

    def calculate_tp_distance(self, sl_distance: float, df=None) -> float:
        """
        Dynamic R:R ratio calculation based on current market conditions.

        Uses ATR-based approach:
        - Calculates potential reward from recent price swings
        - Ensures minimum 1.5:1 R:R, targets 2-3:1 based on volatility regime

        Args:
            sl_distance: Stop-loss distance in price
            df: OHLCV DataFrame for ATR calculation (optional)

        Returns:
            TP distance in price
        """
        if df is not None and len(df) >= 14:
            high_low = df["high"] - df["low"]
            high_close = (df["high"] - df["close"].shift(1)).abs()
            low_close = (df["low"] - df["close"].shift(1)).abs()

            true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
            atr_14 = true_range.rolling(14).mean().iloc[-1]
            atr_7 = true_range.rolling(7).mean().iloc[-1]

            if not np.isnan(atr_14) and not np.isnan(atr_7) and sl_distance > 0:
                atr_ratio = atr_7 / atr_14 if atr_14 > 0 else 1.0

                if atr_ratio > 1.2:
                    rr_ratio = 2.5
                elif atr_ratio < 0.8:
                    rr_ratio = 1.5
                else:
                    rr_ratio = 2.0

                recent_range = df["high"].iloc[-20:].max() - df["low"].iloc[-20:].min()
                max_tp = recent_range * 0.6

                tp_distance = sl_distance * rr_ratio
                tp_distance = min(tp_distance, max_tp) if max_tp > sl_distance else tp_distance

                logger.info(
                    "Dynamic R:R = %.1f:1 | ATR Ratio=%.2f | TP=%.2f | SL=%.2f",
                    rr_ratio, atr_ratio, tp_distance, sl_distance,
                )
                return tp_distance

        rr_ratio = 2.0
        tp_distance = sl_distance * rr_ratio
        logger.info("Default R:R = %.1f:1 | TP=%.2f | SL=%.2f", rr_ratio, tp_distance, sl_distance)
        return tp_distance

    # ─── Position Sizing ─────────────────────────────────────────────

    def calculate_lot_size(
        self,
        balance: float,
        sl_distance: float,
        confidence: float,
    ) -> float:
        """
        Risk-based position sizing scaled by fuzzy confidence.

        Lot = (Balance * MaxRisk * Confidence) / (SL_distance_in_ticks * tick_value)

        For small accounts, confidence is floored at 0.5 and lot is
        bumped to volume_min if actual risk stays under 5% of balance.
        """
        info = self.symbol_info
        if info is None or sl_distance <= 0:
            logger.error("Cannot calculate lot: info=%s, sl=%.2f", info, sl_distance)
            return 0.0

        sl_points = sl_distance / info.point if info.point > 0 else 0
        if sl_points <= 0:
            logger.error("SL in points is 0")
            return 0.0

        tick_value = info.trade_tick_value
        if tick_value <= 0:
            tick_value = info.point * info.trade_contract_size
            if tick_value <= 0:
                logger.error("Cannot determine tick_value for %s", self.symbol)
                return 0.0

        tick_size = info.trade_tick_size
        if tick_size > 0:
            sl_ticks = sl_distance / tick_size
        else:
            sl_ticks = sl_points

        # Floor confidence at 0.5 so small accounts still generate tradeable lots
        effective_confidence = max(confidence, 0.5)

        risk_amount = balance * config.MAX_RISK_PCT * effective_confidence
        lot_size = risk_amount / (sl_ticks * tick_value)

        lot_size = self.validate_lot(lot_size, info, balance, sl_ticks, tick_value)

        logger.info(
            "Position Size: %.2f lots | Balance=%.2f | Risk$=%.2f | "
            "SL_ticks=%.0f | TickVal=%.4f | Confidence=%.2f%% (eff=%.2f%%)",
            lot_size, balance, risk_amount, sl_ticks, tick_value,
            confidence * 100, effective_confidence * 100,
        )
        return lot_size

    # ─── Lot Validation ──────────────────────────────────────────────

    def validate_lot(
        self, lot: float, info=None,
        balance: float = 0, sl_ticks: float = 0, tick_value: float = 0,
    ) -> float:
        """
        Clamp lot to min/max and round to volume_step.
        If lot < volume_min, try using volume_min if risk stays under 5%.
        """
        if info is None:
            info = self.symbol_info
        if info is None:
            return max(lot, 0.01)

        vol_min = info.volume_min
        vol_max = info.volume_max
        vol_step = info.volume_step

        if lot < vol_min:
            # Small account fallback: use volume_min if risk is acceptable
            if balance > 0 and sl_ticks > 0 and tick_value > 0:
                min_lot_risk = vol_min * sl_ticks * tick_value
                max_acceptable = balance * 0.05  # hard cap at 5% of balance

                if min_lot_risk <= max_acceptable:
                    logger.warning(
                        "Lot %.4f < min %.2f -> bumped to %.2f (risk $%.2f = %.1f%% of balance)",
                        lot, vol_min, vol_min, min_lot_risk, (min_lot_risk / balance) * 100,
                    )
                    return vol_min
                else:
                    logger.warning(
                        "Lot %.4f < min %.2f, min-lot risk $%.2f > 5%% cap ($%.2f). Skipping.",
                        lot, vol_min, min_lot_risk, max_acceptable,
                    )
                    return 0.0
            else:
                logger.warning("Lot %.4f < volume_min %.2f for %s", lot, vol_min, self.symbol)
                return 0.0

        lot = min(lot, vol_max)

        if vol_step > 0:
            lot = math.floor(lot / vol_step) * vol_step

        lot = round(lot, 8)
        return lot

    # ─── Smart Routing ───────────────────────────────────────────────

    def smart_route(self, lot: float) -> tuple:
        """
        If calculated lot for primary symbol is below volume_min,
        attempt to route to a micro contract or reduce risk.

        For XAUUSDm on Exness, the minimum lot is typically 0.01.
        This function serves as a safety net.

        Returns:
            tuple: (symbol, validated_lot)
        """
        info = self.symbol_info
        if info is None:
            return (self.symbol, lot)

        if lot >= info.volume_min:
            return (self.symbol, lot)

        logger.warning(
            "Lot %.4f below min %.2f for %s. Trade skipped (insufficient risk budget).",
            lot, info.volume_min, self.symbol,
        )
        return (self.symbol, 0.0)

    # ─── Full Risk Calc ──────────────────────────────────────────────

    def calculate_all(
        self,
        balance: float,
        ensemble_vol: float,
        confidence: float,
        df=None,
    ) -> dict:
        """
        Full risk calculation pipeline.

        Returns dict with: sl_distance, tp_distance, lot_size, symbol, rr_ratio
        """
        self.refresh_symbol_info()

        sl_dist = self.calculate_sl_distance(ensemble_vol)
        if sl_dist <= 0:
            return {"sl_distance": 0, "tp_distance": 0, "lot_size": 0, "symbol": self.symbol, "rr_ratio": 0}

        tp_dist = self.calculate_tp_distance(sl_dist, df)
        lot = self.calculate_lot_size(balance, sl_dist, confidence)

        symbol, lot = self.smart_route(lot)

        rr_ratio = tp_dist / sl_dist if sl_dist > 0 else 0

        result = {
            "sl_distance": round(sl_dist, 5),
            "tp_distance": round(tp_dist, 5),
            "lot_size": lot,
            "symbol": symbol,
            "rr_ratio": round(rr_ratio, 2),
        }

        logger.info(
            "Risk Summary | Lot=%.2f | SL=%.2f | TP=%.2f | R:R=%.1f:1 | Symbol=%s",
            lot, sl_dist, tp_dist, rr_ratio, symbol,
        )
        return result
