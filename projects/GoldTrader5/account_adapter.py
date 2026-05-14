"""
AccountAdapter — Runtime symbol info and lot calculation.
NEVER hardcode pip/point/lot. ALL sizing from broker's symbol_info() at startup.
"""

import math
import logging
from typing import Optional

# Top-level import so unittest.mock.patch("account_adapter.mt5") works.
# Falls back gracefully if MetaTrader5 is not installed (no-MT5 test environments).
try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover
    mt5 = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


class AccountAdapter:
    """
    Loads and stores runtime symbol/account info from MT5 at startup.
    Provides lot calculation, price normalization, and SL validation.
    """

    def __init__(self, symbol: str):
        self.symbol = symbol

        # Populated by validate_at_startup()
        self.digits: int = 2
        self.point: float = 0.01
        self.tick_size: float = 0.01
        self.tick_value: float = 1.0
        self.contract_size: float = 100.0
        self.volume_min: float = 0.01
        self.volume_max: float = 500.0
        self.volume_step: float = 0.01
        self.stops_level: int = 0       # Broker minimum SL distance (points)

        self._validated = False

    def validate_at_startup(self) -> None:
        """
        Pull all required values from MT5 at startup.
        Raises SystemExit on account/symbol mismatch.
        Must be called once before any lot calculations.
        """

        acc = mt5.account_info()
        info = mt5.symbol_info(self.symbol)

        if acc is None or info is None:
            raise SystemExit(
                f"Cannot read account/symbol info for {self.symbol}. "
                "Is MT5 connected and symbol added to Market Watch?"
            )

        # Detect cent vs standard mismatch
        is_cent = acc.currency in ("USC", "USc")
        symbol_cent = self.symbol.endswith("c")
        symbol_std = self.symbol.endswith("m")

        if is_cent and symbol_std:
            raise SystemExit(
                f"MISMATCH: Cent account ({acc.currency}) + Standard symbol ({self.symbol})!"
            )
        if not is_cent and symbol_cent:
            raise SystemExit(
                f"MISMATCH: Standard account ({acc.currency}) + Cent symbol ({self.symbol})!"
            )

        # Store all runtime values
        self.digits = info.digits
        self.point = info.point
        self.tick_size = info.trade_tick_size
        self.tick_value = info.trade_tick_value
        self.contract_size = info.trade_contract_size
        self.volume_min = info.volume_min
        self.volume_max = info.volume_max
        self.volume_step = info.volume_step
        self.stops_level = info.trade_stops_level

        self._validated = True

        logger.info(
            "Account: login=%d, currency=%s, balance=%.2f",
            acc.login, acc.currency, acc.balance,
        )
        logger.info(
            "Symbol: %s, digits=%d, point=%s, tick_size=%s, tick_value=%.4f, "
            "contract=%s, vol_min=%s, vol_max=%s, vol_step=%s, stops=%d",
            self.symbol, self.digits, self.point, self.tick_size, self.tick_value,
            self.contract_size, self.volume_min, self.volume_max,
            self.volume_step, self.stops_level,
        )

    def calculate_lot(self, balance: float, sl_price_dist: float,
                      risk_pct: float) -> float:
        """
        Calculate lot size from risk parameters.

        Formula: lot = (balance * risk_pct) / (sl_ticks * tick_value)

        Rules:
        - If calculated lot < volume_min → return 0.0 (skip trade, no clamping)
        - Cap at volume_max
        - FLOOR round to volume_step (never round UP to avoid exceeding risk)
        - Return 0.0 if after floor-rounding lot < volume_min

        Args:
            balance: Account balance in account currency
            sl_price_dist: SL distance in price units (e.g. 1.50 for $1.50)
            risk_pct: Risk as fraction (e.g. 0.01 for 1%)

        Returns:
            Lot size rounded DOWN, or 0.0 if trade should be skipped.
        """
        if sl_price_dist <= 0 or risk_pct <= 0 or balance <= 0:
            logger.warning("calculate_lot: invalid inputs balance=%.2f sl=%.5f risk=%.4f",
                           balance, sl_price_dist, risk_pct)
            return 0.0

        risk_amount = balance * risk_pct
        sl_ticks = sl_price_dist / self.tick_size
        lot = risk_amount / (sl_ticks * self.tick_value)

        # Skip if below broker minimum — never clamp UP
        if lot < self.volume_min:
            logger.warning(
                "SKIP: calculated lot %.4f < volume_min %.2f (balance=%.2f, sl=%.5f, risk=%.4f)",
                lot, self.volume_min, balance, sl_price_dist, risk_pct,
            )
            return 0.0

        # Cap at broker maximum
        lot = min(lot, self.volume_max)

        # FLOOR round to volume_step
        if self.volume_step > 0:
            steps = math.floor((lot + 1e-9) / self.volume_step)
            lot = steps * self.volume_step

        # Verify still >= min after floor rounding
        if lot < self.volume_min:
            logger.warning(
                "SKIP: lot %.4f after floor < volume_min %.2f",
                lot, self.volume_min,
            )
            return 0.0

        # Dynamic decimal places from volume_step (0.01→2, 0.1→1, 0.001→3)
        decimals = max(0, math.ceil(-math.log10(self.volume_step))) \
            if self.volume_step > 0 else 2
        return round(lot, int(decimals))

    def normalize_price(self, price: float) -> float:
        """Round price to broker's required digits. MUST call before order_send."""
        return round(price, self.digits)

    def validate_sl_distance(self, entry_price: float, sl_price: float) -> tuple[bool, str]:
        """
        Validate that SL distance meets broker's minimum stops_level.
        Returns (ok, reason).
        """
        dist_points = abs(entry_price - sl_price) / self.point
        min_points = self.stops_level
        if dist_points < min_points - 1e-9:  # >= min is OK
            return False, (
                f"SL too close: {dist_points:.1f} pts < stops_level {min_points} pts"
            )
        return True, ""

    @property
    def is_validated(self) -> bool:
        return self._validated

    def snapshot(self) -> dict:
        """Return a dict of all runtime values for logging/auditing."""
        return {
            "symbol": self.symbol,
            "digits": self.digits,
            "point": self.point,
            "tick_size": self.tick_size,
            "tick_value": self.tick_value,
            "contract_size": self.contract_size,
            "volume_min": self.volume_min,
            "volume_max": self.volume_max,
            "volume_step": self.volume_step,
            "stops_level": self.stops_level,
        }
