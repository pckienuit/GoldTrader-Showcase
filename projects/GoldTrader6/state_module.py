"""
State persistence module for GoldTrader6.

Provides atomic save/load of trading state to survive bot restarts.
Implements atomic write (write-to-temp → rename) to prevent corruption.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from config import STATE_FILE

log = logging.getLogger(__name__)


@dataclass
class OrderState:
    """Serializable state of a single order."""
    order_id: int
    order_type: str
    limit_price: float
    sl: float
    tp: float
    lot: float
    placed_at_bar: int
    status: str
    fill_price: Optional[float] = None
    fill_bar: Optional[int] = None
    current_sl: Optional[float] = None
    pnl: float = 0.0
    regime: str = ""
    fuzzy_score: float = 0.0
    mt5_ticket: Optional[int] = None


@dataclass
class CircuitBreakerState:
    """Serializable state of the circuit breaker."""
    consecutive_losses: int = 0
    paused_until_ts: Optional[str] = None  # ISO format string


@dataclass
class MetricsState:
    """Serializable state of trading metrics."""
    initial_balance: float = 10_000.0
    current_balance: float = 10_000.0
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    consecutive_wins: int = 0
    consecutive_losses: int = 0


@dataclass
class StateSchema:
    """Root state schema for the entire bot state."""
    version: str = "1.0"
    saved_at: str = ""
    last_bar_index: int = 0
    last_regime: str = ""
    orders: list = field(default_factory=list)
    circuit_breaker: CircuitBreakerState = field(default_factory=CircuitBreakerState)
    metrics: MetricsState = field(default_factory=MetricsState)
    regime_history: list = field(default_factory=list)


def _order_to_state(order: Any) -> OrderState:
    """Convert an Order dataclass instance to OrderState."""
    return OrderState(
        order_id=order.order_id,
        order_type=order.order_type,
        limit_price=order.limit_price,
        sl=order.sl,
        tp=order.tp,
        lot=order.lot,
        placed_at_bar=order.placed_at_bar,
        status=order.status,
        fill_price=getattr(order, "fill_price", None),
        fill_bar=getattr(order, "fill_bar", None),
        current_sl=getattr(order, "current_sl", None),
        pnl=getattr(order, "pnl", 0.0),
        regime=getattr(order, "regime", ""),
        fuzzy_score=getattr(order, "fuzzy_score", 0.0),
        mt5_ticket=getattr(order, "mt5_ticket", None),
    )


def _state_to_order(state: OrderState) -> dict:
    """Convert OrderState back to dict (for Order dataclass reconstruction)."""
    return asdict(state)


def _serialize_datetime(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.isoformat()


def _deserialize_datetime(ts: Optional[str]) -> Optional[datetime]:
    if ts is None:
        return None
    return datetime.fromisoformat(ts)


class StateManager:
    """
    Manages atomic persistence of trading state.

    State includes:
    - Open/filled orders
    - Circuit breaker state
    - Metrics (balance, win/loss counts, consecutive streaks)
    - Regime history

    Uses atomic write pattern:
    1. Write to temp file
    2. Rename temp to target (atomic on POSIX, near-atomic on Windows)
    """

    def __init__(self, state_file: Path = STATE_FILE):
        self.state_file = Path(state_file)
        self.temp_file = self.state_file.with_suffix(".tmp")
        self._ensure_dir()

    def _ensure_dir(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

    def save(
        self,
        orders: list,
        circuit_breaker: Any,
        metrics: Any,
        last_bar_index: int = 0,
        last_regime: str = "",
        regime_history: Optional[list] = None,
    ) -> bool:
        """
        Atomically save current state to disk.

        Args:
            orders: List of Order dataclass instances
            circuit_breaker: CircuitBreaker dataclass instance
            metrics: BacktestMetrics instance
            last_bar_index: Last processed bar index
            last_regime: Last detected regime
            regime_history: List of recent regime values

        Returns:
            True if save succeeded, False otherwise
        """
        try:
            # Serialize orders
            order_states = [_order_to_state(o) for o in orders]

            # Serialize circuit breaker
            cb_state = CircuitBreakerState(
                consecutive_losses=circuit_breaker.consecutive_losses,
                paused_until_ts=_serialize_datetime(getattr(circuit_breaker, "paused_until", None)),
            )

            # Serialize metrics
            metrics_state = MetricsState(
                initial_balance=getattr(metrics, "initial_balance", 10_000.0),
                current_balance=getattr(metrics, "balance", 10_000.0),
                total_trades=getattr(metrics, "total_trades", 0),
                wins=getattr(metrics, "wins", 0),
                losses=getattr(metrics, "losses", 0),
                consecutive_wins=getattr(metrics, "consecutive_wins", 0),
                consecutive_losses=circuit_breaker.consecutive_losses,
            )

            # Build root schema
            schema = StateSchema(
                version="1.0",
                saved_at=datetime.now().isoformat(),
                last_bar_index=last_bar_index,
                last_regime=last_regime,
                orders=[asdict(s) for s in order_states],
                circuit_breaker=asdict(cb_state),
                metrics=asdict(metrics_state),
                regime_history=regime_history or [],
            )

            # Atomic write: write to temp, then rename
            json_str = json.dumps(asdict(schema), indent=2)

            with open(self.temp_file, "w", encoding="utf-8") as f:
                f.write(json_str)

            # Atomic rename (overwrites existing target)
            os.replace(str(self.temp_file), str(self.state_file))

            log.debug(f"State saved: {len(order_states)} orders, bar={last_bar_index}")
            return True

        except Exception as e:
            log.error(f"State save failed: {e}")
            # Clean up temp file if it exists
            if self.temp_file.exists():
                try:
                    self.temp_file.unlink()
                except Exception:
                    pass
            return False

    def load(self) -> Optional[StateSchema]:
        """
        Load state from disk.

        Returns:
            StateSchema instance if file exists and is valid, None otherwise
        """
        if not self.state_file.exists():
            log.debug("No state file found, starting fresh")
            return None

        try:
            with open(self.state_file, encoding="utf-8") as f:
                raw = json.load(f)

            # Basic validation
            if "version" not in raw or "orders" not in raw:
                log.warning("State file missing required fields")
                return None

            schema = StateSchema(
                version=raw.get("version", "1.0"),
                saved_at=raw.get("saved_at", ""),
                last_bar_index=raw.get("last_bar_index", 0),
                last_regime=raw.get("last_regime", ""),
                orders=raw.get("orders", []),
                circuit_breaker=CircuitBreakerState(**raw.get("circuit_breaker", {})),
                metrics=MetricsState(**raw.get("metrics", {})),
                regime_history=raw.get("regime_history", []),
            )

            log.info(
                f"State loaded: {len(schema.orders)} orders, "
                f"last_bar={schema.last_bar_index}, saved_at={schema.saved_at}"
            )
            return schema

        except Exception as e:
            log.error(f"State load failed: {e}")
            return None

    def restore_circuit_breaker(self, cb: Any, schema: StateSchema) -> None:
        """Restore circuit breaker state from loaded schema."""
        cb.consecutive_losses = schema.circuit_breaker.consecutive_losses
        if schema.circuit_breaker.paused_until_ts:
            cb.paused_until = _deserialize_datetime(schema.circuit_breaker.paused_until_ts)
        log.debug(f"Circuit breaker restored: losses={cb.consecutive_losses}, paused_until={cb.paused_until}")

    def restore_orders(self, schema: StateSchema) -> list:
        """Restore orders from loaded schema. Returns list of OrderState dicts."""
        log.debug(f"Restored {len(schema.orders)} orders from state")
        return schema.orders

    def delete(self) -> bool:
        """Delete state file. Returns True if deleted or didn't exist."""
        try:
            if self.state_file.exists():
                self.state_file.unlink()
                log.info("State file deleted")
            return True
        except Exception as e:
            log.error(f"State file delete failed: {e}")
            return False


# Singleton instance
_state_manager: Optional[StateManager] = None


def get_state_manager(state_file: Optional[Path] = None) -> StateManager:
    """Get singleton StateManager instance."""
    global _state_manager
    if _state_manager is None:
        _state_manager = StateManager(state_file or STATE_FILE)
    return _state_manager


# Standalone functions for convenience
def save_state(**kwargs) -> bool:
    """Save state using singleton manager."""
    return get_state_manager().save(**kwargs)


def load_state() -> Optional[StateSchema]:
    """Load state using singleton manager."""
    return get_state_manager().load()


if __name__ == "__main__":
    import logging

    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    print("Testing StateManager...")

    sm = get_state_manager()

    # Test save
    success = sm.save(
        orders=[],
        circuit_breaker=type("MockCB", (), {"consecutive_losses": 2, "paused_until": None})(),
        metrics=type("MockMetrics", (), {
            "initial_balance": 10_000.0,
            "balance": 10_500.0,
            "total_trades": 10,
            "wins": 7,
            "losses": 3,
        })(),
        last_bar_index=999,
        last_regime="normal",
        regime_history=["normal", "normal", "shock"],
    )
    print(f"Save result: {success}")

    # Test load
    schema = sm.load()
    if schema:
        print(f"Loaded: {schema.version}, {len(schema.orders)} orders, bar={schema.last_bar_index}")
        print(f"  Metrics: balance={schema.metrics.current_balance}, wins={schema.metrics.wins}")

    # Test delete
    sm.delete()
    print("State file deleted")

    print("\n[PASS] state_module OK")
