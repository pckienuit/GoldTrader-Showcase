"""
GoldTrader5 — Central Configuration
All constants, thresholds, and KPIs live here.
NO symbol-specific values (digits, pip, tick) — those come from runtime symbol_info().
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ─── Symbol & Account ────────────────────────────────────────────────────────
SYMBOL = os.getenv("SYMBOL", "XAUUSDm")
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")

# ─── Timeframes ───────────────────────────────────────────────────────────────
TF_SIGNAL = "M30"      # Main signal timeframe
TF_TRAIL = "M5"        # Trailing timeframe
TF_CONTEXT = "H1"      # Volatility context

BARS_M30 = 200
BARS_M5 = 100
BARS_H1 = 200

# ─── Main Loop Timing ─────────────────────────────────────────────────────────
LOOP_SLEEP_S = 0.5          # Main loop poll interval
TRAILING_INTERVAL_S = 2.0   # Trailing SL poll interval
CANDLE_SYNC_BUFFER_S = 2.0  # Seconds after candle boundary before firing signal

# ─── MT5 Rate Limiter ─────────────────────────────────────────────────────────
MT5_MIN_REQUEST_INTERVAL_MS = 100   # Min ms between MT5 calls (Exness ToS)
MT5_CALL_TIMEOUT_S = 5              # Timeout for each MT5 call wrapper

# ─── Risk Tiers (% of balance) ───────────────────────────────────────────────
RISK_NORMAL_PCT = 0.01          # 1.0% — default
RISK_STRONG_CLUSTER_PCT = 0.015 # 1.5% — cluster 3/4 or 4/4
RISK_POST_LOSSES_PCT = 0.005    # 0.5% — after 3 consecutive losses
RISK_HIGH_DD_PCT = 0.003        # 0.3% — DD > 5% from peak

STRONG_CLUSTER_MIN_HITS = 3     # Minimum cluster agreements for strong signal (out of 4)
CONSECUTIVE_LOSS_THRESHOLD = 3  # Switch to reduced risk after N losses

# ─── SL / TP ──────────────────────────────────────────────────────────────────
SL_ATR_MULTIPLIER = 1.5         # SL = ATR(14) x this
TP_RR_MIN = 1.5                 # Minimum R:R
TP_RR_MAX = 2.5                 # Maximum R:R (scales with cluster confidence)

# ─── Trailing Stop (3-step, values in ATR multiples) ─────────────────────────
TRAIL_BE_ATR = 0.4              # Break-even trigger
TRAIL_S1_ATR = 0.8              # Step-1 trigger
TRAIL_S2_ATR = 1.5              # Step-2 trigger
TRAIL_S1_DIST_ATR = 0.3         # Step-1 trail distance
TRAIL_S2_DIST_ATR = 0.15        # Step-2 trail distance
TRAIL_BE_BUFFER_POINTS = 5      # Buffer above entry for BE (in price points)
MIN_TRAIL_STEP_POINTS = 20      # Anti-spam: min delta to send MODIFY (20 pts = 2 pips)

# ─── Circuit Breakers ─────────────────────────────────────────────────────────
DAILY_LOSS_LIMIT_PCT = 0.03         # 3% — trigger MANAGE_ONLY
DD_EMERGENCY_PCT = 0.12             # 12% from peak — trigger EMERGENCY_CLOSE
DD_HIGH_PCT = 0.05                  # 5% — switch to reduced risk tier
CONSECUTIVE_LOSS_COOLDOWN_S = 3600  # 1 hour cooldown after 5 losses
CONSECUTIVE_LOSS_STATE_TRIGGER = 5  # 5 losses → MANAGE_ONLY

# Kill-switch thresholds (after 100 trades)
KILL_WR_THRESHOLD = 0.40    # Live WR < 40% → STOPPED
KILL_PF_THRESHOLD = 0.80    # Live PF < 0.8 → STOPPED
KILL_MIN_TRADES = 100       # Minimum trades before kill-switch evaluates

# ─── Spread / Veto ────────────────────────────────────────────────────────────
SPREAD_VETO_MULTIPLIER = 2.0        # Block if spread > 2x session p80
SPREAD_TRACKER_MIN_SAMPLES = 50     # Min samples before using live percentile
SPREAD_SESSION_FALLBACKS = {        # Fallback spread thresholds (points) per session
    "ASIA": 25,
    "EUROPE": 35,
    "OVERLAP": 50,
    "US": 30,
}

# ─── News Filter ──────────────────────────────────────────────────────────────
NEWS_BLOCK_MINUTES = 30     # Skip trade if high-impact news within 30 min
NEWS_SYMBOLS = ["USD", "XAU", "GOLD"]
NEWS_CALENDAR_URL = os.getenv("NEWS_CALENDAR_URL", "https://nfs.faireconomy.media/ff_calendar_thisweek.json")

# ─── Decision Thresholds ──────────────────────────────────────────────────────
# fuzzy_conf = firing_strength (nguong mo thuc): normalized aggregated MF area.
# Sweep results (9 combos, 4-window WF):
#   0.18/dyn: PF=1.088 Sharpe=0.576 DD=13.7% — best dynamic-risk PASS
#   0.15/0.5%: PF=1.129 Sharpe=1.09 DD=10.5% — best fixed-risk (signal quality)
# NOTE: 0.18 too close to typical calm-market firing_strength (~0.175)
#       causing 24h+ trade starvation. Lowered to 0.15 (2026-04-08).
MIN_FUZZY_CONFIDENCE = 0.15     # Minimum fuzzy firing_strength to trade
MIN_CLUSTER_SCORE = 0.25        # Minimum |cluster_score| to trade

# ─── HealthCheck ──────────────────────────────────────────────────────────────
TICK_STALE_TIMEOUT_S = 60   # If no new tick for 60s → DISCONNECTED

# ─── HTTP Daemon ──────────────────────────────────────────────────────────────
HTTP_TIMEOUT_S = 10             # MANDATORY timeout for all requests.get()
HTTP_DAEMON_POLL_S = 60         # Daemon sleep between refresh cycles
MACRO_FRED_URL = os.getenv("MACRO_FRED_URL", "")
MACRO_GATE_ENABLED = False      # Off by default for M30 scalping

# ─── Adaptive Engine ─────────────────────────────────────────────────────────
ADAPTIVE_MIN_TRADES = 100
ADAPTIVE_LEARNING_RATE = 0.02
ADAPTIVE_LEARNING_DECAY = 0.995
ADAPTIVE_REVERT_TRADES = 30
ADAPTIVE_STATE_PATH = os.getenv("ADAPTIVE_STATE_PATH", "models/adaptive_state.json")
ADAPTIVE_BOUNDS = {
    "long_threshold": (55, 70),
    "short_threshold": (30, 45),
    "min_confidence": (0.10, 0.35),   # recalibrated for firing_strength scale
    "cluster_min": (0.15, 0.40),
}

# ─── Backtest ─────────────────────────────────────────────────────────────────
BT_IS_RATIO = 0.70          # 70% in-sample
BT_WINDOWS = 5              # Walk-forward windows
BT_MIN_OOS_TRADES = 80      # Min trades per OOS window
BT_MIN_MONTHS = 6

# ─── KPIs (SMART targets) ─────────────────────────────────────────────────────
# --- KPIs (SMART targets for asymmetric R:R 1.5-2.5x) -----------------------
# With TP/SL = 2x, breakeven WR = 33%. WR>35% with PF>1.05 is profitable.
KPI_MIN_PROFIT_FACTOR = 1.05
KPI_MIN_WIN_RATE = 0.35         # Adjusted for high R:R (was 0.55 for R:R=1x)
KPI_MAX_DRAWDOWN = 0.18
KPI_MIN_SHARPE = 0.8
KPI_MIN_TRADES_WEEK = 8
KPI_MAX_TRADES_WEEK = 25
KPI_MAX_HOLD_HOURS = 8

# ─── Logging ──────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
TRADE_LOG_PATH = os.getenv("TRADE_LOG_PATH", "logs/trades.jsonl")
DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"  # Safe default: dry run
