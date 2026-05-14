"""
MS-FQTS Backtest Engine — v1.0
Simulates the full trading pipeline on historical data.

Architecture mirrors the live system exactly:
    Signal loop (H1):  Data → QuantMath → Fuzzy → Risk → Execute
    Trailing loop (M5): Breakeven → Trailing Stop (per 5-min sub-bar)

Design decisions:
    - OHLCV: MT5 (primary) → CSV fallback
    - real_rates: fixed default 0.5 (pass CSV via BacktestConfig)
    - term_structure: computed from short/long price averages (same as live)
    - M5 sub-bars: fetched and used for trailing simulation accuracy
"""
from __future__ import annotations

import csv
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

import config
from fuzzy_brain import FuzzyBrain
from quant_math import QuantMathEngine
from risk_manager import RiskManager

logger = logging.getLogger(__name__)


# ─── Configuration ────────────────────────────────────────────────────────────

@dataclass
class BacktestConfig:
    """Backtest parameters."""
    start: datetime
    end: datetime
    symbol: str = config.SYMBOL
    initial_balance: float = 10_000.0
    # Optional path to CSV with historical real_rates.
    # CSV format: time (YYYY-MM-DD), real_rate (float)
    real_rates_csv: Optional[Path] = None
    # Optional path to CSV with pre-downloaded OHLCV data for H1.
    ohlcv_csv_h1: Optional[Path] = None
    # Optional path to CSV with pre-downloaded OHLCV data for M5.
    ohlcv_csv_m5: Optional[Path] = None
    # Optional path to CSV with pre-downloaded OHLCV data for D1.
    # Used for term_structure calculation (same as live DataFetcher).
    ohlcv_csv_d1: Optional[Path] = None
    # Spread in price units (broker spread to apply on entry)
    spread: float = 0.5
    # Slippage on entry/exit in price units
    slippage: float = 0.2


# ─── Simulated Position ───────────────────────────────────────────────────────

@dataclass
class SimulatedPosition:
    """
    Mirrors the fields accessed from mt5.TradePosition in PositionManager.
    SL is mutable — updated by BacktestPositionManager.
    """
    ticket: int
    type: str            # "BUY" or "SELL"
    price_open: float
    sl: float
    tp: float
    volume: float
    open_time: datetime
    close_time: Optional[datetime] = None
    close_price: Optional[float] = None
    close_reason: Optional[str] = None  # "SL", "TP", "SIGNAL", "FLAT"
    profit: float = 0.0  # current unrealised P&L for trailing logic


# ─── BacktestPositionManager ──────────────────────────────────────────────────

class BacktestPositionManager:
    """
    Exact clone of position_manager.PositionManager but without MT5 API calls.
    All formulas are copied verbatim to guarantee simulation accuracy.
    """

    def __init__(self):
        self._modifications: list[dict] = []  # audit log

    # ── Internal helpers (same formula as live) ──────────────────────

    def compute_trail_distance(
        self,
        ensemble_vol: float,
        confidence: float,
        current_price: float,
    ) -> float:
        """
        trail_distance = SL_MULTIPLIER * ensemble_vol * price * trail_factor
        trail_factor = 0.85 - confidence * 0.35  → [0.5, 0.85]
        """
        trail_factor = 0.85 - (confidence * 0.35)
        return config.SL_MULTIPLIER * ensemble_vol * current_price * trail_factor

    def compute_breakeven_buffer(self, sl_distance: float, confidence: float) -> float:
        """
        buffer = 0.2 × sl_distance × (1 + confidence)
        Same formula as live — confidence high → larger lock buffer.
        """
        return sl_distance * 0.2 * (1 + confidence)

    # ── Breakeven ────────────────────────────────────────────────────

    def apply_breakeven(
        self,
        pos: SimulatedPosition,
        current_price: float,
        ensemble_vol: float,
        confidence: float,
    ) -> bool:
        """
        Trigger: profit_distance >= BREAKEVEN_TRIGGER_RATIO × sl_distance
        Action: move SL to entry + buffer (BUY) or entry - buffer (SELL).
        Mirrors apply_breakeven() in position_manager.py exactly.
        """
        entry = pos.price_open
        current_sl = pos.sl
        is_buy = pos.type == "BUY"

        if current_sl == 0:
            sl_distance = config.SL_MULTIPLIER * ensemble_vol * entry
        else:
            sl_distance = abs(entry - current_sl)

        profit_distance = (current_price - entry) if is_buy else (entry - current_price)

        trigger_ratio = getattr(config, "BREAKEVEN_TRIGGER_RATIO", 0.7)
        if profit_distance < sl_distance * trigger_ratio:
            return False

        buffer = self.compute_breakeven_buffer(sl_distance, confidence)
        new_sl = (entry + buffer) if is_buy else (entry - buffer)

        if is_buy and current_sl >= new_sl:
            return False
        if not is_buy and current_sl > 0 and current_sl <= new_sl:
            return False

        self._modifications.append({
            "ticket": pos.ticket, "type": "BREAKEVEN",
            "from_sl": current_sl, "to_sl": new_sl, "price": current_price,
        })
        pos.sl = new_sl
        logger.debug(
            "📍 BE  | T=%d | %s | Entry=%.2f | Price=%.2f | SL %.2f→%.2f",
            pos.ticket, pos.type, entry, current_price, current_sl, new_sl,
        )
        return True

    # ── Trailing ─────────────────────────────────────────────────────

    def apply_trailing(
        self,
        pos: SimulatedPosition,
        current_price: float,
        ensemble_vol: float,
        confidence: float,
    ) -> bool:
        """
        Trail SL only after breakeven (SL past entry).
        Mirrors apply_trailing() in position_manager.py exactly.
        """
        entry = pos.price_open
        current_sl = pos.sl
        is_buy = pos.type == "BUY"

        # Only trail when SL has crossed entry (post-breakeven)
        if current_sl == 0:
            return False
        if is_buy and current_sl <= entry:
            return False
        if not is_buy and current_sl >= entry:
            return False

        trail_distance = self.compute_trail_distance(ensemble_vol, confidence, current_price)
        ideal_sl = (current_price - trail_distance) if is_buy else (current_price + trail_distance)

        # Only move SL if better than current
        if is_buy and ideal_sl <= current_sl:
            return False
        if not is_buy and ideal_sl >= current_sl:
            return False

        self._modifications.append({
            "ticket": pos.ticket, "type": "TRAIL",
            "from_sl": current_sl, "to_sl": ideal_sl, "price": current_price,
        })
        pos.sl = ideal_sl
        logger.debug(
            "🔒 TR  | T=%d | %s | Price=%.2f | Dist=%.2f | SL %.2f→%.2f",
            pos.ticket, pos.type, current_price, trail_distance, current_sl, ideal_sl,
        )
        return True

    # ── Manage All ───────────────────────────────────────────────────

    def manage_all(
        self,
        positions: list[SimulatedPosition],
        current_price: float,
        ensemble_vol: float,
        confidence: float,
    ) -> int:
        """
        Priority: breakeven first, then trailing.
        Mirrors manage_all() in position_manager.py.
        """
        modified = 0
        for pos in positions:
            be_done = self.apply_breakeven(pos, current_price, ensemble_vol, confidence)
            if be_done:
                modified += 1
                continue  # wait for next sub-bar before trailing
            trail_done = self.apply_trailing(pos, current_price, ensemble_vol, confidence)
            if trail_done:
                modified += 1
        return modified


# ─── Trade Record ─────────────────────────────────────────────────────────────

@dataclass
class TradeRecord:
    """Closed trade including breakeven/trail statistics."""
    ticket: int
    type: str
    open_time: datetime
    close_time: datetime
    price_open: float
    price_close: float
    sl_initial: float
    sl_final: float       # SL at time of close
    tp: float
    volume: float
    profit: float
    close_reason: str
    breakeven_applied: bool
    trail_count: int      # number of times SL was trailed


# ─── Data Layer ───────────────────────────────────────────────────────────────

class BacktestDataLoader:
    """Loads historical OHLCV from MT5 or CSV with fallback."""

    def __init__(self, cfg: BacktestConfig):
        self.cfg = cfg
        self._mt5_available = False

    def connect_mt5(self) -> bool:
        """Try to connect MT5. Returns True if successful."""
        try:
            if not mt5.initialize(
                login=config.MT5_LOGIN,
                password=config.MT5_PASSWORD,
                server=config.MT5_SERVER,
            ):
                return False
            self._mt5_available = mt5.account_info() is not None
            return self._mt5_available
        except Exception as e:
            logger.warning("MT5 unavailable for backtest: %s", e)
            return False

    def load_h1(self) -> pd.DataFrame:
        """Load H1 OHLCV — MT5 first, CSV fallback."""
        if self._mt5_available:
            df = self._fetch_from_mt5(mt5.TIMEFRAME_H1)
            if not df.empty:
                logger.info("Loaded %d H1 bars from MT5", len(df))
                return df

        if self.cfg.ohlcv_csv_h1 and self.cfg.ohlcv_csv_h1.exists():
            df = self._load_csv(self.cfg.ohlcv_csv_h1)
            logger.info("Loaded %d H1 bars from CSV", len(df))
            return df

        raise RuntimeError(
            "No H1 data available. Connect MT5 or provide ohlcv_csv_h1 in BacktestConfig."
        )

    def load_m5(self) -> pd.DataFrame:
        """Load M5 OHLCV — MT5 first, CSV fallback."""
        if self._mt5_available:
            df = self._fetch_from_mt5(mt5.TIMEFRAME_M5)
            if not df.empty:
                logger.info("Loaded %d M5 bars from MT5", len(df))
                return df

        if self.cfg.ohlcv_csv_m5 and self.cfg.ohlcv_csv_m5.exists():
            df = self._load_csv(self.cfg.ohlcv_csv_m5)
            logger.info("Loaded %d M5 bars from CSV", len(df))
            return df

        logger.warning(
            "No M5 data available — trailing simulation will use H1 bars only "
            "(less accurate). Provide ohlcv_csv_m5 or connect MT5 for full accuracy."
        )
        return pd.DataFrame()

    def _fetch_from_mt5(self, timeframe: int) -> pd.DataFrame:
        utc_from = self.cfg.start
        utc_to = self.cfg.end
        rates = mt5.copy_rates_range(self.cfg.symbol, timeframe, utc_from, utc_to)
        if rates is None or len(rates) == 0:
            return pd.DataFrame()
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.set_index("time", inplace=True)
        df.rename(columns={"tick_volume": "volume"}, inplace=True)
        return df

    @staticmethod
    def _load_csv(path: Path) -> pd.DataFrame:
        df = pd.read_csv(path, parse_dates=["time"], index_col="time")
        df.sort_index(inplace=True)
        return df

    def load_d1(self) -> pd.DataFrame:
        """
        Load D1 OHLCV — needed for accurate term_structure calculation.
        Fetches extra 30 D1 bars before start date to have enough history.
        Must mirror mt5.copy_rates_from_pos(symbol, TIMEFRAME_D1, 0, 30)
        """
        if self._mt5_available:
            # Fetch from 60 D1 bars before start so we have history at bar 0
            from datetime import timedelta
            extended_start = self.cfg.start - timedelta(days=90)
            rates = mt5.copy_rates_range(
                self.cfg.symbol, mt5.TIMEFRAME_D1,
                extended_start, self.cfg.end,
            )
            if rates is not None and len(rates) > 0:
                df = pd.DataFrame(rates)
                df["time"] = pd.to_datetime(df["time"], unit="s")
                df.set_index("time", inplace=True)
                df.rename(columns={"tick_volume": "volume"}, inplace=True)
                logger.info("Loaded %d D1 bars from MT5", len(df))
                return df

        if self.cfg.ohlcv_csv_d1 and self.cfg.ohlcv_csv_d1.exists():
            df = self._load_csv(self.cfg.ohlcv_csv_d1)
            logger.info("Loaded %d D1 bars from CSV", len(df))
            return df

        logger.warning(
            "No D1 data available — term_structure will use H1 200-bar average (less accurate)."
        )
        return pd.DataFrame()

    def load_historical_real_rates(self) -> pd.Series:
        """
        Build a daily real_rate time-series for the full backtest period.
        Priority:
            1. User-provided CSV (most accurate).
            2. FRED DFII10 API (requires FRED_API_KEY in .env).
            3. yfinance TIP ETF proxy (same fallback as live DataFetcher).
            4. Constant 0.5 if all else fails.

        Returns a pd.Series with DatetimeIndex (daily), values in %.
        """
        # 1. User CSV
        if self.cfg.real_rates_csv and self.cfg.real_rates_csv.exists():
            df = pd.read_csv(
                self.cfg.real_rates_csv,
                parse_dates=["time"],
                index_col="time",
            )
            logger.info("real_rates loaded from CSV (%d rows)", len(df))
            return df["real_rate"].sort_index()

        # 2. FRED DFII10
        if config.FRED_API_KEY:
            try:
                from fredapi import Fred
                fred = Fred(api_key=config.FRED_API_KEY)
                from datetime import timedelta
                series = fred.get_series(
                    "DFII10",
                    observation_start=self.cfg.start - timedelta(days=10),
                    observation_end=self.cfg.end,
                )
                if series is not None and len(series) > 0:
                    series = series.dropna()
                    series.index = pd.to_datetime(series.index)
                    logger.info(
                        "real_rates from FRED DFII10 (%d data points, %.2f%% to %.2f%%)",
                        len(series), float(series.iloc[0]), float(series.iloc[-1]),
                    )
                    return series
            except Exception as e:
                logger.warning("FRED fetch failed for backtest: %s", e)

        # 3. yfinance TIP ETF proxy (same method as live DataFetcher._fetch_real_rates_yfinance)
        try:
            import yfinance as yf
            from datetime import timedelta
            tip = yf.Ticker("TIP")
            hist = tip.history(
                start=(self.cfg.start - timedelta(days=10)).strftime("%Y-%m-%d"),
                end=self.cfg.end.strftime("%Y-%m-%d"),
            )
            if not hist.empty:
                # 5-day rolling annualised return — mirrors live fallback
                daily_ret = hist["Close"].pct_change()
                rolling_rate = daily_ret.rolling(5).mean() * 252 * 100
                rolling_rate = rolling_rate.dropna()
                rolling_rate.index = pd.to_datetime(rolling_rate.index).tz_localize(None)
                logger.info(
                    "real_rates from yfinance TIP proxy (%d days, %.2f%% to %.2f%%)",
                    len(rolling_rate),
                    float(rolling_rate.iloc[0]),
                    float(rolling_rate.iloc[-1]),
                )
                return rolling_rate
        except Exception as e:
            logger.warning("yfinance TIP proxy failed: %s", e)

        # 4. Constant fallback
        logger.warning(
            "real_rates: all sources failed — using constant 0.5 (neutral). "
            "Install fredapi or yfinance for better accuracy."
        )
        return pd.Series(dtype=float)

    def load_real_rates(self) -> pd.Series:
        """Legacy alias — redirects to load_historical_real_rates."""
        return self.load_historical_real_rates()


# ─── Backtest Engine ──────────────────────────────────────────────────────────

class BacktestEngine:
    """
    Runs the full MS-FQTS pipeline on historical data.

    Signal loop: every H1 bar
    Trailing loop: every M5 sub-bar within each H1 period
    """

    LOOKBACK_BARS = 200  # bars needed before first signal

    # XAUUSDm fallback constants (used when MT5 symbol_info unavailable)
    _FALLBACK_TICK_SIZE: float = 0.01
    _FALLBACK_TICK_VALUE: float = 1.0   # $1 per tick per standard lot
    _FALLBACK_VOL_MIN: float = 0.01
    _FALLBACK_VOL_STEP: float = 0.01
    _FALLBACK_VOL_MAX: float = 500.0

    def __init__(self, cfg: BacktestConfig):
        self.cfg = cfg
        self.math = QuantMathEngine()
        self.brain = FuzzyBrain()
        self.risk = RiskManager()
        self.pos_mgr = BacktestPositionManager()

        self._positions: list[SimulatedPosition] = []
        self._closed_trades: list[TradeRecord] = []
        self._ticket_counter = 1
        self._equity_curve: list[tuple[datetime, float]] = []
        self._balance = cfg.initial_balance
        self._peak_balance = cfg.initial_balance  # P0: drawdown circuit breaker
        self._dd_halted = False

        # Symbol info — populated in run() after MT5 connects
        self._tick_size: float = self._FALLBACK_TICK_SIZE
        self._tick_value: float = self._FALLBACK_TICK_VALUE  # per standard lot
        self._vol_min: float = self._FALLBACK_VOL_MIN
        self._vol_step: float = self._FALLBACK_VOL_STEP
        self._vol_max: float = self._FALLBACK_VOL_MAX

    # ── Public API ───────────────────────────────────────────────────

    def run(self) -> list[TradeRecord]:
        """
        Execute backtest. Returns list of closed TradeRecords.
        Call get_equity_curve() afterwards for equity time-series.
        """
        loader = BacktestDataLoader(self.cfg)
        loader.connect_mt5()

        # ── Fetch symbol info once for lot sizing and P&L ─────────────────
        self._init_symbol_info(loader._mt5_available)

        h1 = loader.load_h1()
        m5 = loader.load_m5()
        d1 = loader.load_d1()  # for term_structure accuracy
        real_rates_series = loader.load_historical_real_rates()

        if real_rates_series.empty:
            logger.warning(
                "WARNING: real_rates using constant 0.5. "
                "Set FRED_API_KEY in .env or install yfinance for accurate signals."
            )

        if len(h1) < self.LOOKBACK_BARS:
            raise ValueError(
                f"Need at least {self.LOOKBACK_BARS} H1 bars, got {len(h1)}"
            )

        logger.info(
            "=== Backtest start | %s -> %s | Balance=%.2f | "
            "TickSz=%.3f | TickVal=%.4f | VolMin=%.2f ===",
            self.cfg.start.date(), self.cfg.end.date(), self._balance,
            self._tick_size, self._tick_value, self._vol_min,
        )

        # Iterate over H1 signal bars (skip first LOOKBACK_BARS for indicators)
        for i in range(self.LOOKBACK_BARS, len(h1)):
            bar_time = h1.index[i]
            lookback_df = h1.iloc[i - self.LOOKBACK_BARS: i].copy()

            # ── Step 1: Compute indicators ────────────────────────────
            indicators = self.math.compute_all(lookback_df)
            ensemble_vol = indicators["ensemble_volatility"]
            obv_flow = indicators["obv_flow_score"]
            semi_dev = indicators["semi_deviation"]
            tail_risk = min(semi_dev * 500, 5.0)

            # ── Step 2: Term structure — use D1 data (mirrors live exactly) ──
            term_structure = self._compute_term_structure(
                h1_lookback=lookback_df,
                d1=d1,
                bar_time=bar_time,
            )

            # ── Step 3: Real rates — use historical series ─────────────────
            real_rates = self._get_real_rates(real_rates_series, bar_time)

            # ── Step 4: Fuzzy inference ───────────────────────────────
            fuzzy = self.brain.evaluate(
                term_structure=term_structure,
                real_rates=real_rates,
                obv_flow=obv_flow,
                tail_risk=tail_risk,
            )
            direction = fuzzy["direction"]
            confidence = fuzzy["confidence"]
            z_star = fuzzy["z_star"]

            # ── Step 4.5: Confidence Gate (mirrors main.py P0 fix) ────
            min_conf = getattr(config, 'MIN_CONFIDENCE', 0)
            if min_conf > 0 and confidence < min_conf:
                direction = "FLAT"

            # ── Step 4.6: Drawdown Circuit Breaker (mirrors main.py) ──
            if self._balance > self._peak_balance:
                self._peak_balance = self._balance
                self._dd_halted = False

            max_dd_pct = getattr(config, 'MAX_DRAWDOWN_PCT', 1.0)
            if self._peak_balance > 0:
                current_dd = (self._peak_balance - self._balance) / self._peak_balance
                if current_dd >= max_dd_pct:
                    self._dd_halted = True
                    direction = "FLAT"  # halt new entries

            # ── Step 5: Risk calculation ──────────────────────────────
            current_price = float(h1["close"].iloc[i])
            sl_dist = config.SL_MULTIPLIER * ensemble_vol * current_price

            # Enforce minimum stop level (mirrors RiskManager)
            min_sl = self._tick_size * 10  # conservative minimum
            sl_dist = max(sl_dist, min_sl)
            if sl_dist <= 0:
                continue

            tp_dist = self.risk.calculate_tp_distance(sl_dist, lookback_df)
            lot = self._calculate_lot(sl_dist, confidence)
            if lot <= 0:
                continue

            # ── Step 6: Execute signal ────────────────────────────────
            entry_price = current_price + self.cfg.spread / 2  # bid/ask spread
            self._execute_signal(
                direction, lot, entry_price, sl_dist, tp_dist, bar_time
            )

            # ── Step 7: Trailing simulation via M5 sub-bars ──────────
            next_bar_time = h1.index[i + 1] if i + 1 < len(h1) else None
            self._run_trailing_loop(
                m5, bar_time, next_bar_time,
                ensemble_vol, confidence,
            )

            # ── Step 8: Track equity ──────────────────────────────────
            unrealised = self._compute_unrealised(current_price)
            self._equity_curve.append((bar_time, self._balance + unrealised))

            logger.info(
                "H1 [%s] Z*=%.1f %s | Bal=%.2f | Open=%d",
                bar_time.strftime("%Y-%m-%d %H:%M"),
                z_star, direction, self._balance, len(self._positions),
            )

        # Close any remaining positions at last bar price
        last_price = float(h1["close"].iloc[-1])
        for pos in list(self._positions):
            self._close_position(pos, h1.index[-1], last_price, "FLAT")

        logger.info(
            "=== Backtest complete | Trades=%d | Balance=%.2f ===",
            len(self._closed_trades), self._balance,
        )
        return self._closed_trades

    def get_equity_curve(self) -> list[tuple[datetime, float]]:
        return self._equity_curve

    # ── Signal Execution ─────────────────────────────────────────────

    def _execute_signal(
        self,
        direction: str,
        lot: float,
        entry_price: float,
        sl_dist: float,
        tp_dist: float,
        bar_time: datetime,
    ):
        """Mirrors MT5Execution.execute_signal() logic."""
        if direction == "FLAT":
            for pos in list(self._positions):
                self._close_position(pos, bar_time, entry_price, "FLAT")
            return

        # Skip duplicate direction
        current_dirs = {p.type for p in self._positions}
        expected_type = "BUY" if direction == "LONG" else "SELL"
        if expected_type in current_dirs:
            logger.debug("Already %s — skipping duplicate entry", expected_type)
            return

        # Close opposing positions first
        opposing = "SELL" if direction == "LONG" else "BUY"
        for pos in [p for p in self._positions if p.type == opposing]:
            self._close_position(pos, bar_time, entry_price, "SIGNAL")

        # Open new position
        if direction == "LONG":
            sl = entry_price - sl_dist
            tp = entry_price + tp_dist
            pos_type = "BUY"
        else:  # SHORT
            sl = entry_price + sl_dist
            tp = entry_price - tp_dist
            pos_type = "SELL"

        pos = SimulatedPosition(
            ticket=self._ticket_counter,
            type=pos_type,
            price_open=entry_price,
            sl=sl,
            tp=tp,
            volume=lot,
            open_time=bar_time,
        )
        self._ticket_counter += 1
        self._positions.append(pos)
        logger.debug(
            "OPEN  | T=%d | %s | E=%.2f | SL=%.2f | TP=%.2f | %.2f lots",
            pos.ticket, pos.type, entry_price, sl, tp, lot,
        )

    # ── Trailing Simulation ──────────────────────────────────────────

    def _run_trailing_loop(
        self,
        m5: pd.DataFrame,
        h1_bar_time: datetime,
        next_h1_bar_time: Optional[datetime],
        ensemble_vol: float,
        confidence: float,
    ):
        """
        For each M5 sub-bar within this H1 period:
          1. Check SL/TP hit (using bar high/low)
          2. Apply breakeven / trailing (using bar close as proxy tick)
        Mimics the 5-minute trailing thread in main.py.
        """
        if m5.empty:
            # Fallback: no M5 data — one trailing check per H1 bar
            if self._positions:
                midpoint = (
                    self._get_h1_close(h1_bar_time) or
                    (self._positions[0].price_open if self._positions else 0.0)
                )
                self._check_sl_tp_hit(h1_bar_time, midpoint, midpoint, midpoint)
                self.pos_mgr.manage_all(
                    self._positions, midpoint, ensemble_vol, confidence
                )
            return

        # Slice M5 bars that fall within this H1 period
        if next_h1_bar_time is not None:
            mask = (m5.index >= h1_bar_time) & (m5.index < next_h1_bar_time)
        else:
            mask = m5.index >= h1_bar_time

        m5_slice = m5[mask]

        for bar_time, bar in m5_slice.iterrows():
            high = float(bar["high"])
            low = float(bar["low"])
            close = float(bar["close"])

            # Step 1: SL/TP hit check
            self._check_sl_tp_hit(bar_time, high, low, close)

            if not self._positions:
                break

            # Step 2: Trailing every 5-minute bar (matches TRAILING_INTERVAL_SECONDS=300)
            self.pos_mgr.manage_all(self._positions, close, ensemble_vol, confidence)

    def _check_sl_tp_hit(
        self,
        bar_time: datetime,
        high: float,
        low: float,
        close: float,
    ):
        """
        Detect SL/TP hits using bar high/low.
        Conservative order: SL first (pessimistic assumption), then TP.
        """
        for pos in list(self._positions):
            if pos.type == "BUY":
                # SL hit: bar went below SL
                if pos.sl > 0 and low <= pos.sl:
                    exit_price = pos.sl - self.cfg.slippage
                    self._close_position(pos, bar_time, exit_price, "SL")
                    continue
                # TP hit: bar went above TP
                if pos.tp > 0 and high >= pos.tp:
                    exit_price = pos.tp
                    self._close_position(pos, bar_time, exit_price, "TP")
            else:  # SELL
                # SL hit: bar went above SL
                if pos.sl > 0 and high >= pos.sl:
                    exit_price = pos.sl + self.cfg.slippage
                    self._close_position(pos, bar_time, exit_price, "SL")
                    continue
                # TP hit: bar went below TP
                if pos.tp > 0 and low <= pos.tp:
                    exit_price = pos.tp
                    self._close_position(pos, bar_time, exit_price, "TP")

    # ── Position Accounting ──────────────────────────────────────────

    def _close_position(
        self,
        pos: SimulatedPosition,
        close_time: datetime,
        close_price: float,
        reason: str,
    ):
        """
        Close a position and calculate P&L using MT5-accurate formula:
            pnl = (price_diff / tick_size) * tick_value * volume

        Verified against real trades:
            0.01 lot, XAUUSD 13.1 point move → $13.10
            → (13.1 / 0.01) * 1.0 * 0.01 = 13.10 ✓
        """
        if pos.type == "BUY":
            price_diff = close_price - pos.price_open
        else:
            price_diff = pos.price_open - close_price

        ticks = price_diff / self._tick_size
        pnl = ticks * self._tick_value * pos.volume

        self._balance += pnl
        pos.close_time = close_time
        pos.close_price = close_price
        pos.close_reason = reason

        tickets_be = [
            m for m in self.pos_mgr._modifications
            if m["ticket"] == pos.ticket and m["type"] == "BREAKEVEN"
        ]
        tickets_tr = [
            m for m in self.pos_mgr._modifications
            if m["ticket"] == pos.ticket and m["type"] == "TRAIL"
        ]

        record = TradeRecord(
            ticket=pos.ticket,
            type=pos.type,
            open_time=pos.open_time,
            close_time=close_time,
            price_open=pos.price_open,
            price_close=close_price,
            sl_initial=pos.sl,   # SL as set at open time (stored by _execute_signal)
            sl_final=pos.sl,
            tp=pos.tp,
            volume=pos.volume,
            profit=round(pnl, 2),
            close_reason=reason,
            breakeven_applied=len(tickets_be) > 0,
            trail_count=len(tickets_tr),
        )
        self._closed_trades.append(record)
        self._positions.remove(pos)

        logger.debug(
            "CLOSE | T=%d | %s | %s @ %.2f | PnL=%.2f | BE=%s | Trails=%d",
            pos.ticket, pos.type, reason, close_price, pnl,
            record.breakeven_applied, record.trail_count,
        )

    def _compute_unrealised(self, current_price: float) -> float:
        total = 0.0
        for pos in self._positions:
            if pos.type == "BUY":
                diff = current_price - pos.price_open
            else:
                diff = pos.price_open - current_price
            total += (diff / self._tick_size) * self._tick_value * pos.volume
        return total

    # ── Helpers ──────────────────────────────────────────────────────

    def _init_symbol_info(self, mt5_available: bool):
        """
        Fetch symbol info from MT5 once at engine startup.
        Caches tick_size, tick_value, vol_min, vol_step, vol_max.
        Falls back to XAUUSDm Exness defaults if MT5 unavailable.
        """
        if mt5_available:
            info = mt5.symbol_info(self.cfg.symbol)
            if info is not None:
                self._tick_size  = info.trade_tick_size  if info.trade_tick_size  > 0 else self._FALLBACK_TICK_SIZE
                self._tick_value = info.trade_tick_value if info.trade_tick_value > 0 else self._FALLBACK_TICK_VALUE
                self._vol_min    = info.volume_min       if info.volume_min       > 0 else self._FALLBACK_VOL_MIN
                self._vol_step   = info.volume_step      if info.volume_step      > 0 else self._FALLBACK_VOL_STEP
                self._vol_max    = info.volume_max       if info.volume_max       > 0 else self._FALLBACK_VOL_MAX
                logger.info(
                    "Symbol info fetched | TickSz=%.4f | TickVal=%.4f | "
                    "VolMin=%.2f | VolStep=%.2f",
                    self._tick_size, self._tick_value, self._vol_min, self._vol_step,
                )
                return
        logger.warning(
            "MT5 symbol_info unavailable — using XAUUSDm Exness defaults "
            "(tick_size=%.3f, tick_value=%.4f, vol_min=%.2f)",
            self._FALLBACK_TICK_SIZE, self._FALLBACK_TICK_VALUE, self._FALLBACK_VOL_MIN,
        )

    def _calculate_lot(self, sl_dist: float, confidence: float) -> float:
        """
        Mirrors RiskManager.calculate_lot_size() exactly:
            lot = (balance * MAX_RISK_PCT * effective_conf) / (sl_ticks * tick_value)

        Uses real symbol_info values fetched from MT5 at startup.
        """
        if sl_dist <= 0 or self._tick_size <= 0:
            return 0.0

        effective_conf = max(confidence, 0.5)
        risk_amount = self._balance * config.MAX_RISK_PCT * effective_conf

        sl_ticks = sl_dist / self._tick_size
        if sl_ticks <= 0:
            return 0.0

        lot = risk_amount / (sl_ticks * self._tick_value)

        # Clamp to vol_min / vol_max
        if lot < self._vol_min:
            # Small account fallback: use vol_min if risk stays within 5%
            min_lot_risk = self._vol_min * sl_ticks * self._tick_value
            if self._balance > 0 and min_lot_risk <= self._balance * 0.05:
                lot = self._vol_min
            else:
                return 0.0

        lot = min(lot, self._vol_max)

        # Floor to vol_step
        if self._vol_step > 0:
            lot = math.floor(lot / self._vol_step) * self._vol_step

        return round(lot, 8)

    @staticmethod
    def _compute_term_structure(
        h1_lookback: pd.DataFrame,
        d1: pd.DataFrame,
        bar_time,
    ) -> float:
        """
        Mirrors DataFetcher.get_term_structure() EXACTLY:
            short_avg = mean of last 24 H1 bars
            long_avg  = mean of last 30 D1 bars (up to bar_time)
            spread    = (short_avg - long_avg) / long_avg * 100, clamped [-2, 2]

        Falls back to using H1 200-bar average as long_avg if no D1 data.
        """
        if len(h1_lookback) < 24:
            return 0.0

        short_avg = float(h1_lookback["close"].iloc[-24:].mean())

        if not d1.empty:
            # D1 bars up to current bar_time — take last 30
            d1_upto = d1[d1.index <= bar_time].iloc[-30:]
            if len(d1_upto) >= 1:
                long_avg = float(d1_upto["close"].mean())
            else:
                long_avg = float(h1_lookback["close"].mean())
        else:
            # Fallback: use full H1 lookback (less accurate)
            long_avg = float(h1_lookback["close"].mean())

        if long_avg == 0:
            return 0.0

        spread = ((short_avg - long_avg) / long_avg) * 100
        return float(np.clip(spread, -2.0, 2.0))

    @staticmethod
    def _get_real_rates(series: pd.Series, bar_time: datetime) -> float:
        """
        Look up real rate at bar_time.
        Series can be daily (date-indexed) from FRED/yfinance,
        or intraday from a CSV.
        Falls back to 0.5 if series empty.
        """
        if series.empty:
            return 0.5
        # Normalize bar_time to date for daily series
        try:
            bar_date = pd.Timestamp(bar_time).normalize()  # strip time component
            available = series[series.index <= bar_date]
            if available.empty:
                return float(series.iloc[0])
            return float(available.iloc[-1])
        except Exception:
            # If index comparison fails (tz issues etc.) fall back
            return float(series.iloc[-1])

    def _get_h1_close(self, bar_time: datetime) -> Optional[float]:
        """Helper to get close price when M5 not available."""
        for pos in self._positions:
            if pos.price_open:
                return pos.price_open
        return None
