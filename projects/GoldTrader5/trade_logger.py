"""
TradeLogger — JSONL trade logging with symbol_info snapshot.

Each log entry contains:
  - Signal inputs (fuzzy, cluster, quant)
  - Decision (direction, confidence, lot, sl, tp)
  - AccountAdapter snapshot (symbol_info at time of trade)
  - Result (when trade closes)
  - Timestamps (UTC)

Format: one JSON object per line (JSONL / ndjson).
Thread-safe: writes are serialised by GIL (single write call per entry).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from config import TRADE_LOG_PATH

logger = logging.getLogger(__name__)


class TradeLogger:
    """
    Append-only JSONL logger for trade events.
    Creates parent directory on first write.
    """

    def __init__(self, path: str = TRADE_LOG_PATH):
        self.path = Path(path)
        self._ensure_dir()

    def _ensure_dir(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _write(self, record: dict[str, Any]) -> None:
        """Append a single JSON record to the JSONL file."""
        record["_ts"] = datetime.now(timezone.utc).isoformat()
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, default=str) + "\n")
        except OSError as exc:
            logger.error("TradeLogger write failed: %s", exc)

    # ── Signal cycle log (before trade decision) ─────────────────────────────

    def log_signal(
        self,
        candle_time: Any,
        fuzzy_inputs: dict,
        cluster_inputs: dict,
        fuzzy_score: float,
        fuzzy_conf: float,
        cluster_direction: str,
        cluster_score: float,
        veto_blocked: bool,
        news_blocked: bool,
        macro_allowed: bool,
        decision: str,            # "LONG" | "SHORT" | "FLAT" | "SKIP"
        skip_reason: str = "",
    ) -> None:
        self._write({
            "event": "SIGNAL",
            "candle_time": candle_time,
            "fuzzy_inputs": fuzzy_inputs,
            "cluster_inputs": cluster_inputs,
            "fuzzy_score": round(fuzzy_score, 3),
            "fuzzy_conf": round(fuzzy_conf, 4),
            "cluster_direction": cluster_direction,
            "cluster_score": round(cluster_score, 4),
            "veto_blocked": veto_blocked,
            "news_blocked": news_blocked,
            "macro_allowed": macro_allowed,
            "decision": decision,
            "skip_reason": skip_reason,
        })

    # ── Trade open log ────────────────────────────────────────────────────────

    def log_open(
        self,
        ticket: int,
        direction: str,
        lot: float,
        entry_price: float,
        sl_price: float,
        tp_price: float,
        risk_pct: float,
        risk_tier: str,
        atr_value: float,
        symbol_info_snapshot: dict,
        dry_run: bool = False,
    ) -> None:
        self._write({
            "event": "TRADE_OPEN",
            "ticket": ticket,
            "direction": direction,
            "lot": lot,
            "entry_price": entry_price,
            "sl_price": sl_price,
            "tp_price": tp_price,
            "risk_pct": risk_pct,
            "risk_tier": risk_tier,
            "atr_value": round(atr_value, 4),
            "symbol_info": symbol_info_snapshot,
            "dry_run": dry_run,
        })

    # ── Trade close log ───────────────────────────────────────────────────────

    def log_close(
        self,
        ticket: int,
        direction: str,
        lot: float,
        entry_price: float,
        close_price: float,
        pnl: float,
        close_reason: str,        # "TP" | "SL" | "EMERGENCY" | "MANUAL"
        trail_step: str = "NONE",
    ) -> None:
        self._write({
            "event": "TRADE_CLOSE",
            "ticket": ticket,
            "direction": direction,
            "lot": lot,
            "entry_price": entry_price,
            "close_price": close_price,
            "pnl": round(pnl, 2),
            "close_reason": close_reason,
            "trail_step_at_close": trail_step,
        })

    # ── State change log ─────────────────────────────────────────────────────

    def log_state(self, old_state: str, new_state: str, reason: str = "") -> None:
        self._write({
            "event": "STATE_CHANGE",
            "old_state": old_state,
            "new_state": new_state,
            "reason": reason,
        })

    # ── Error log ────────────────────────────────────────────────────────────

    def log_error(self, context: str, error: str) -> None:
        self._write({
            "event": "ERROR",
            "context": context,
            "error": error,
        })

    # ── Session summary ───────────────────────────────────────────────────────

    def log_session_summary(
        self,
        total_trades: int,
        win_rate: float,
        profit_factor: float,
        max_dd: float,
        balance: float,
    ) -> None:
        self._write({
            "event": "SESSION_SUMMARY",
            "total_trades": total_trades,
            "win_rate": round(win_rate, 4),
            "profit_factor": round(profit_factor, 4),
            "max_dd": round(max_dd, 4),
            "balance": round(balance, 2),
        })
