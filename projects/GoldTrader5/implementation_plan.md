# GoldTrader5 — FINAL Implementation Plan

> **Version**: FINAL (merged v4 + v4.1 + v4.2 + Round 5)
> **Single Source of Truth** — Tất cả bản plan trước đều superseded bởi file này.
> **Total fixes applied**: 35 (từ 5 vòng review)

---

## 1. Tổng quan

### Mục tiêu

Bot scalping XAUUSDm trên Exness, dựa trên **lý thuyết quần tụ** (đa tín hiệu đồng thuận), sử dụng **fuzzy logic** đánh giá "chất lượng setup" + **cluster engine** đánh giá "hướng đi", chạy trên M30 signal + M5 trailing.

### Account & Symbol

| Item | Giá trị | Ghi chú |
|------|---------|---------|
| Account type | **Standard** | Suffix `-m` |
| Symbol | `XAUUSDm` | Nếu Cent → `XAUUSDc` + bật adapter |
| Balance | $2,000 USD | USD thực, KHÔNG phải cents |
| Base currency | USD | Validate runtime |
| Leverage | Theo Exness | Đọc từ `account_info()` |
| Digits, point, tick_size, tick_value, contract_size, volume_min/max/step, stops_level | **Runtime từ `symbol_info()`** | KHÔNG hardcode |

### Timeframes

| TF | Vai trò |
|----|---------|
| **M30** | Signal chính — Fuzzy + Cluster inference |
| **M5** | Execution — Trailing SL mỗi 2 giây |
| **H1** | Context — Ensemble Volatility window |

### KPI (SMART)

| KPI | Target | Scope |
|-----|--------|-------|
| Profit Factor | > 1.2 | OOS aggregate |
| Win Rate | > 55% | OOS aggregate |
| Max Drawdown | < 12% | Rolling |
| Sharpe | > 0.8 | Annualized |
| Trades/week | 8-25 | Weekly avg |
| Max hold time | < 8h | Per trade |

### Kill-switch (tắt bot)

| Trigger | Action |
|---------|--------|
| Live WR < 40% sau 100 trades | STOPPED |
| Live PF < 0.8 sau 100 trades | STOPPED |
| DD > 12% from peak | EMERGENCY_CLOSE |
| Daily loss > 3% | MANAGE_ONLY đến hết ngày |
| 5 consecutive losses | MANAGE_ONLY 1 hour |

---

## 2. Kiến trúc

### Nguyên tắc thiết kế

> **Zero Overlap**: FuzzyBrain ∩ ClusterEngine = ∅. Không biến nào dùng chung.
>
> **Backtestable**: Scoring (Fuzzy + Cluster) chỉ dùng OHLCV. Tick/spread = veto only.
>
> **Single-Thread MT5**: Mọi MT5 calls tuần tự trong 1 thread. HTTP API ở daemon thread riêng.
>
> **No Hardcode**: Mọi sizing dùng runtime `symbol_info()`. Không hardcode pip/point/lot.
>
> **Fail-Safe**: Thiếu data = KHÔNG trade. Mọi gate phải pass trước khi execute.

### Architecture Diagram

```mermaid
graph TB
    subgraph "Startup"
        AA["AccountAdapter<br/>(runtime symbol_info)"]
    end

    subgraph "State Machine"
        SM["BotStateMachine<br/>RUNNING / MANAGE_ONLY /<br/>EMERGENCY_CLOSE /<br/>DISCONNECTED / STOPPED"]
    end

    subgraph "Background Daemon Thread - HTTP only"
        HD_N["NewsFilter.fetch<br/>HTTP Calendar"]
        HD_M["MacroGate.evaluate<br/>HTTP FRED"]
        HD_N --> RAM_N["_calendar RAM"]
        HD_M --> RAM_R["_regime RAM"]
    end

    subgraph "Main Thread - MT5 only"
        subgraph "Health Gate"
            HC["HealthCheck<br/>tick freshness / terminal / equity"]
        end

        subgraph "Data"
            DF["DataFetcher MT5<br/>M30 / M5 / H1"]
        end

        subgraph "Scoring - OHLCV only"
            QM["QuantMathEngine"]
            FB["FuzzyBrain v3<br/>5 inputs quality"]
            CE["ClusterEngine v2<br/>4 dims direction"]
        end

        subgraph "Veto"
            VF["VetoFilter<br/>session spread"]
        end

        subgraph "Decision"
            DM["DecisionMaker"]
            RK["RiskManager<br/>AccountAdapter sizing"]
        end

        subgraph "Execution"
            EX["MT5Execution<br/>rate-limited"]
            PM["PositionManager<br/>2s poll trailing"]
        end
    end

    subgraph "Logging"
        TL["TradeLogger JSONL"]
        AP["AdaptiveEngine<br/>bounded decayed"]
    end

    AA --> SM
    SM --> HC
    HC --> DF
    DF --> QM
    QM --> FB
    QM --> CE
    RAM_N -.->|read| DM
    RAM_R -.->|read| DM
    FB --> DM
    CE --> DM
    VF --> DM
    SM --> DM
    DM --> RK
    RK --> EX
    EX --> PM
    PM --> TL
    TL --> AP
```

### Thread Model

| Thread | Chạy gì | Gọi MT5? | Gọi HTTP? |
|--------|---------|----------|-----------|
| **Main** | Signal, Trailing, HealthCheck, Execute | ✅ sequential, timeout-wrapped | ❌ KHÔNG |
| **Daemon** | News fetch, FRED fetch | ❌ KHÔNG | ✅ |

Main thread KHÔNG BAO GIỜ gọi HTTP. Daemon thread KHÔNG BAO GIỜ gọi MT5. Không race condition.

---

## 3. State Machine

```mermaid
stateDiagram-v2
    [*] --> STARTING
    STARTING --> RUNNING: validation ok
    STARTING --> STOPPED: validation fail

    RUNNING --> MANAGE_ONLY: daily loss 3pct\nor 5 losses streak
    RUNNING --> DISCONNECTED: MT5 lost
    RUNNING --> EMERGENCY_CLOSE: DD 12pct

    MANAGE_ONLY --> RUNNING: cooldown elapsed\nor new day
    MANAGE_ONLY --> DISCONNECTED: MT5 lost
    MANAGE_ONLY --> EMERGENCY_CLOSE: DD 12pct

    DISCONNECTED --> RECONNECTING: MT5 back

    RECONNECTING --> RUNNING: DD check OK
    RECONNECTING --> EMERGENCY_CLOSE: DD violated offline
    RECONNECTING --> MANAGE_ONLY: near DD limit

    EMERGENCY_CLOSE --> STOPPED: positions closed

    STOPPED --> [*]
```

| State | Open New | Trailing | Close All | MT5 |
|-------|----------|----------|-----------|-----|
| RUNNING | ✅ | ✅ | — | ✅ |
| MANAGE_ONLY | ❌ | ✅ | — | ✅ |
| DISCONNECTED | ❌ | ❌ | ❌ | ❌ impossible |
| RECONNECTING | ❌ | ❌ | — | check only |
| EMERGENCY_CLOSE | ❌ | ❌ | ✅ | ✅ close |
| STOPPED | ❌ | ❌ | — | ❌ |

**DISCONNECTED logic**: Không cố close (impossible). Server-side SL/TP bảo vệ. Chờ reconnect → check DD → route accordingly.

---

## 4. Phân chia Input — Zero Overlap

### FuzzyBrain v3: 5 Inputs → Setup Quality (KHÔNG chỉ hướng)

| Input | Range | Derive từ | Ý nghĩa |
|-------|-------|-----------|---------|
| `Volatility_Regime` | [0, 5] | GK+Parkinson ensemble H1 | Vol environment |
| `Tail_Risk` | [0, 5] | Semi-deviation M30 | Downside risk |
| `Tick_Activity_Flow` | [-1, 1] | OBV normalized M30 | tick_volume proxy, discounted by tick quality |
| `ADX_Strength` | [0, 60] | ADX M30 | Trend strength |
| `Tick_Activity_Spike` | [0, 3] | tick_vol / SMA(tick_vol, 20) | tick_volume proxy, discounted by tick quality |

> **tick_volume caveat**: MT5 tick_volume = số lần price update, KHÔNG real volume. Spread giãn → tick giả. `tick_quality_score()` discount theo spread ratio → ép về NEUTRAL khi spread rộng.

MF: Mỗi input 3 MF. Consequent: Setup_Quality [0-100], 5 MF (POOR→EXCELLENT). ~18 rules đánh giá chất lượng setup, KHÔNG đoán hướng.

Confidence = **firing_strength** (ngưỡng mờ thực): normalized area of aggregated output MF. Đo mức độ kích hoạt tổng thể — KHÔNG phải khoảng cách từ neutral 50.

### ClusterEngine v2: 4 Dimensions → Direction

| # | Dimension | Bullish +1 | Bearish -1 | Neutral 0 |
|---|-----------|-----------|-----------|-----------|
| 1 | RSI Momentum | RSI < 40 | RSI > 60 | 40-60 |
| 2 | EMA Cross | EMA9 > EMA21 | EMA9 < EMA21 | gần nhau |
| 3 | Price vs EMA50 | Close > EMA50 | Close < EMA50 | gần EMA |
| 4 | Candle Structure | 3+ bull liên tiếp | 3+ bear liên tiếp | mixed |

score = (buy - sell) / 4 → [-1, +1]. Direction = LONG / SHORT / FLAT.

### Verification

```
Fuzzy inputs:  {EnsVol, TailRisk, TickActivityFlow, ADX, TickActivitySpike}
Cluster inputs: {RSI, EMACross, PriceEMA50, CandleStructure}
Intersection = Empty Set
```

### Decision Flow

```python
def decide(fuzzy_z, fuzzy_conf, cluster_dir, cluster_score, macro_regime, veto):
    # fuzzy_conf = firing_strength (normalized aggregated MF area, [0, ~0.44])
    if veto.blocked:                                  return FLAT
    if not macro_allows(macro_regime, cluster_dir):   return FLAT
    if fuzzy_conf < 0.15:                             return FLAT
    if abs(cluster_score) < 0.25:                     return FLAT
    confidence = fuzzy_conf * abs(cluster_score)
    return cluster_dir, confidence
```

---

## 5. Risk and Sizing

### Risk Tiers

| Condition | Risk pct |
|-----------|----------|
| Normal | 1.0% |
| Strong cluster 3/4 or 4/4 | 1.5% |
| After 3 consecutive losses | 0.5% |
| DD > 5% from peak | 0.3% |

### Lot Calculation (AccountAdapter)

```python
def calculate_lot(self, balance, sl_price_dist, risk_pct):
    risk_amount = balance * risk_pct
    sl_ticks = sl_price_dist / self.tick_size
    lot = risk_amount / (sl_ticks * self.tick_value)

    # CRITICAL: Skip if lot < broker min (no volume clamping)
    if lot < self.volume_min:
        logger.warning("SKIP: lot %.4f < min %.2f", lot, self.volume_min)
        return 0.0

    lot = min(lot, self.volume_max)

    # FLOOR rounding (never round UP to avoid exceeding risk)
    if self.volume_step > 0:
        import math
        steps = math.floor((lot + 1e-9) / self.volume_step)
        lot = steps * self.volume_step

    # Verify still >= min after floor
    if lot < self.volume_min:
        return 0.0

    # Dynamic decimals from volume_step (0.01→2, 0.1→1, 0.001→3)
    import math
    decimals = max(0, math.ceil(-math.log10(self.volume_step))) if self.volume_step > 0 else 2
    return round(lot, int(decimals))

def normalize_price(self, price):
    """Round price to broker digits. MUST use before order_send."""
    return round(price, self.digits)
```

### AccountAdapter Startup Validation

```python
def validate_at_startup(self):
    acc = mt5.account_info()
    info = mt5.symbol_info(SYMBOL)

    # Detect account/symbol mismatch
    is_cent = acc.currency in ("USC", "USc")
    symbol_cent = SYMBOL.endswith("c")
    symbol_std = SYMBOL.endswith("m")
    if is_cent and symbol_std:
        raise SystemExit("MISMATCH: Cent account + Standard symbol!")
    if not is_cent and symbol_cent:
        raise SystemExit("MISMATCH: Standard account + Cent symbol!")

    # Store ALL runtime values
    self.digits = info.digits
    self.point = info.point
    self.tick_size = info.trade_tick_size
    self.tick_value = info.trade_tick_value
    self.contract_size = info.trade_contract_size
    self.volume_min = info.volume_min
    self.volume_max = info.volume_max
    self.volume_step = info.volume_step
    self.stops_level = info.trade_stops_level

    # Log everything for audit
    logger.info("Account: %d, Currency: %s, Balance: %.2f", ...)
    logger.info("Symbol: %s, Digits: %d, Point: %s, TickValue: %.4f", ...)
```

### SL/TP

- SL = ATR(14, M30) x SL_MULTIPLIER → validated by adapter.validate_sl_distance()
- TP = SL x dynamic R:R (1.5-2.5 theo cluster confidence)
- If adapter.calculate_lot() returns 0 → skip trade

### Trailing (3-step, M5, poll 2s)

| Step | Trigger | Action |
|------|---------|--------|
| BE | Profit >= ATR x 0.4 | SL → Entry + buffer |
| S1 | Profit >= ATR x 0.8 | Trail ATR x 0.3 |
| S2 | Profit >= ATR x 1.5 | Trail ATR x 0.15 |

**Anti-spam**: Only send MODIFY if `abs(new_sl - current_sl) >= MIN_TRAIL_STEP_POINTS * point` (default 20 points = 2 pips). Prevents Exness anti-abuse flag from micro-SL modifications.

### Circuit Breakers

| Trigger | State |
|---------|-------|
| Daily loss > 3% | MANAGE_ONLY |
| DD > 12% peak | EMERGENCY_CLOSE |
| 5 consecutive losses | MANAGE_ONLY 1h |
| Spread > 2.0x session p80 | Skip trade |
| News within 30 min | Skip trade |
| Data stale | Skip trade |

---

## 6. Fail-Safe Protocol

### HealthCheck (mỗi signal cycle, main thread)

```python
class HealthCheck:
    def __init__(self):
        self._last_tick_msc = 0
        self._last_local_time = time.time()

    def run_all(self):
        for check in [self._mt5_connected, self._tick_fresh, self._equity_ok]:
            ok, reason = check()
            if not ok: return False, reason
        return True, ""

    def _tick_fresh(self):
        """Heartbeat approach: track khi nào tick MỚI xuất hiện.
        Không dùng offset (tránh weekend time-bomb).
        Dùng tick.time_msc để detect tick mới → reset local timer."""
        tick = mt5.symbol_info_tick(SYMBOL)
        if tick is None: return False, "No tick"
        term = mt5.terminal_info()
        if not term or not term.connected: return False, "Disconnected"

        # Tick mới (time_msc thay đổi) → reset heartbeat
        if tick.time_msc != self._last_tick_msc:
            self._last_tick_msc = tick.time_msc
            self._last_local_time = time.time()
            return True, ""

        # Không có tick mới → đo bằng local clock
        age = time.time() - self._last_local_time
        if age > 60: return False, f"Tick stalled {age:.0f}s"
        return True, ""
```

### VetoFilter (session-specific spread)

```python
class SpreadTracker:
    """Track spread PER SESSION, dùng p80 percentile."""
    def __init__(self):
        self._session_spreads = {
            "ASIA": deque(maxlen=500), "EUROPE": deque(maxlen=500),
            "OVERLAP": deque(maxlen=500), "US": deque(maxlen=500),
        }

    def get_threshold(self, session):
        data = self._session_spreads[session]
        if len(data) < 50:
            fallbacks = {"ASIA": 25, "EUROPE": 35, "OVERLAP": 50, "US": 30}
            return fallbacks[session] * SPREAD_VETO_MULTIPLIER
        p80 = sorted(data)[int(len(data) * 0.8)]
        return p80 * SPREAD_VETO_MULTIPLIER  # 2.0x
```

Unified threshold: SPREAD_VETO_MULTIPLIER = 2.0, một giá trị dùng mọi nơi.

### NewsFilter Fail-Safe

Calendar unavailable → NO TRADE (không bỏ qua và trade mù).

### Tick Quality Filter

```python
def tick_quality_score(self, current_spread, median_spread):
    """1.0 = đáng tin, 0.0 = spread giãn, tick_vol giả."""
    if median_spread <= 0: return 0.5
    ratio = current_spread / median_spread
    return max(0.0, min(1.0, 2.0 - ratio))

# OBV/VolAnomaly discounted:
flow = raw_flow * tick_quality  # Spread giãn → flow ≈ 0 (neutral)
```

---

## 7. Threading and I/O

### HttpDaemon (background, HTTP only)

```python
class HttpDaemon:
    """Daemon thread: news + macro HTTP. KHÔNG gọi MT5."""
    def __init__(self, news_filter, macro_gate):
        self._nf = news_filter
        self._mg = macro_gate
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop = True
        self._thread.join(timeout=5)  # Clean shutdown, no zombie

    def _run(self):
        while not self._stop:
            try:
                if self._nf.needs_refresh():
                    cal = self._nf._fetch_raw(timeout=10)  # MANDATORY timeout
                    self._nf._calendar = tuple(cal)  # Immutable snapshot
            except Exception as e:
                logger.error("News: %s", e)
            try:
                if self._mg.needs_refresh():
                    regime = self._mg._compute_regime(timeout=10)  # MANDATORY timeout
                    self._mg._regime = regime  # String = immutable
            except Exception as e:
                logger.error("Macro: %s", e)
            for _ in range(60):
                if self._stop: break
                time.sleep(1)
```

> **MANDATORY**: All `requests.get()` / `requests.post()` MUST include `timeout=10`. Python requests defaults to None (infinite block).

Thread-safety: Daemon writes immutable objects (tuple, string). Main thread reads references. GIL atomic. No lock needed.

### MT5 Timeout Wrapper

```python
_mt5_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

def mt5_call_with_timeout(fn, *args, timeout=5, default=None):
    future = _mt5_executor.submit(fn, *args)
    try:
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        logger.error("MT5 %s timeout %ds", fn.__name__, timeout)
        return default
```

### Main Loop (single-thread, cooperative)

```python
class MainLoop:
    def _main_loop(self):
        while self.state.state != BotState.STOPPED:
            now = time.time()

            # Auto-recovery
            self.state.check_auto_recovery()
            self.state.check_reconnect()

            # Emergency close (only if connected)
            if self.state.should_close_all():
                self._emergency_close_all()
                break

            # Trailing: EVERY 2 SECONDS
            if now - self._last_trail >= 2.0 and self.state.can_manage_existing():
                self._run_trailing()
                self._last_trail = now

            # Signal: candle-sync to M30 boundary (with dedup)
            if self._is_m30_candle_just_closed(now) and self.state.can_open_new():
                self._run_signal_cycle()

            # Kill-switch
            self._check_kill_switch()

            time.sleep(0.5)

    def _is_m30_candle_just_closed(self, now):
        """Sync to actual M30 close, not sleep(1800)."""
        boundary = self._next_m30_boundary()
        return now >= boundary + CANDLE_SYNC_BUFFER and self._last_signal < boundary

    def _run_signal_cycle(self):
        # DEDUP: prevent double-fire for same candle
        data = self.data.fetch_multi_tf()
        candle_time = data["M30"].iloc[-1]["time"]
        if candle_time == getattr(self, "_last_processed_candle", None):
            return  # Already processed this candle
        self._last_processed_candle = candle_time
        # ... rest of signal pipeline ...

    def _next_m30_boundary(self):
        dt = datetime.utcnow()
        if dt.minute < 30:
            b = dt.replace(minute=30, second=0, microsecond=0)
        else:
            b = (dt + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        return b.timestamp()
```

---

## 8. Signal Pipeline (mỗi M30 candle)

```
 1. STATE CHECK  -> state == RUNNING?
 2. HEALTH CHECK -> tick fresh? terminal connected? equity OK?
 3. NEWS CHECK   -> read _calendar from RAM (instant). Near event? skip.
 4. FETCH OHLCV  -> M30(200) + M5(100) + H1(200) via mt5_call_with_timeout
 5. QUANT MATH   -> EnsVol, SemiDev, ADX, OBV, RSI, EMA, ATR, VolAnomaly
 6. TICK QUALITY  -> spread ratio -> discount OBV/VolAnomaly
 7. FUZZY BRAIN  -> 5 inputs -> Z* quality [0-100], firing_strength [0-1]
 8. CLUSTER      -> 4 dims -> direction_score [-1,+1], direction LONG/SHORT/FLAT
 9. MACRO GATE   -> read _regime from RAM. Allows direction?
10. VETO FILTER  -> session spread check
11. DECISION     -> firing_strength >= 0.15 AND |cluster| >= 0.25 AND lot > 0?
12. RISK SIZING  -> adapter.calculate_lot() (may return 0 -> skip)
13. EXECUTE      -> close opposing -> open market order
14. LOG          -> JSONL with all inputs, symbol_info snapshot
```

---

## 9. Backtest Methodology

### Core Principle

Scoring code path identical live and backtest. VetoFilter uses bar spread column (not disabled).

### Spread and Slippage Model

```python
class SpreadModel:
    """Priority 1: recorded profile (scripts/record_spread.py)
       Priority 2: bar spread column x 1.5 (min->avg adjustment)
       Priority 3: fallback conservative values per session"""

class SlippageModel:
    """Session-aware distribution, not fixed."""
    def get_slippage(self, hour_utc):
        if 13 <= hour_utc < 17:  # Overlap
            return random.uniform(0.02, 0.06)
        return random.uniform(0.01, 0.03)
```

### Veto in Backtest

```python
# VetoFilter dùng bar spread column (points), NOT disabled
can_trade, reason = veto.check(
    bar_spread_points=bar["spread"] * 1.5,  # x1.5 vì bar spread = minimum
    session=get_session(bar["time"])
)
```

### Walk-Forward (IS/OOS)

```python
class WalkForwardValidator:
    MIN_MONTHS = 6           # minimum 6 months
    RECOMMENDED_MONTHS = 12
    WINDOWS = 5              # 5 rolling windows
    IS_RATIO = 0.7           # 70% in-sample
    MIN_OOS_TRADES = 80      # each OOS window >= 80 trades

    def run(self):
        all_oos_trades = []
        per_window = []

        for window in self._generate_windows():
            engine = BacktestEngine(window["oos"])
            trades = engine.run()
            all_oos_trades.extend(trades)  # CONCAT not average
            per_window.append(compute_metrics(trades))

        # AGGREGATE from all OOS trades (correct statistics)
        agg = compute_metrics(all_oos_trades)
        return {
            "aggregate": agg,
            "worst_window_pf": min(w["pf"] for w in per_window),
            "worst_window_dd": max(w["dd"] for w in per_window),
            "per_window": per_window,  # debug only
        }
```

Targets: OOS aggregate PF > 1.2, WR > 55%, MaxDD < 15%. Worst window PF > 0.8.

---

## 10. Adaptive Engine (Safeguarded)

```python
class AdaptiveEngine:
    MIN_TRADES = 100            # No learning before 100 trades
    LEARNING_RATE = 0.02        # 2% per update (very slow)
    LEARNING_DECAY = 0.995      # Rate decreases over time
    REVERT_IF_WORSE = 30        # Revert if 30 trades worse than baseline

    BOUNDS = {
        "long_threshold": (55, 70),
        "short_threshold": (30, 45),
        "min_confidence": (0.35, 0.60),
        "cluster_min": (0.15, 0.40),
    }
    # Adjust within BOUNDS only. Auto-revert if worse.
```

---

## 11. MacroGate

```python
class MacroGate:
    """Daily binary gate. Default OFF for M30 scalping."""
    ENABLED = False  # Turn on for swing trading

    def allows_direction(self, direction):
        if not self.ENABLED: return True
        if self._regime == "NEUTRAL": return True
        if self._regime == "BULLISH" and direction == "SHORT": return False
        if self._regime == "BEARISH" and direction == "LONG": return False
        return True
```

---

## 12. Compliance

### Exness ToS Mitigations

| Risk | Mitigation |
|------|-----------|
| Rate abuse | MT5_MIN_REQUEST_INTERVAL_MS = 100 |
| Excessive orders | Max 1 position, MANAGE_ONLY after losses |
| Terminal overload | Single-thread, no parallel MT5 |
| Latency exploit | Bot DOES NOT use latency/arbitrage. Logging proves it. |

### Vietnam Legal

NHNN chưa cấp phép sàn Forex. User tự chịu trách nhiệm. Khuyến nghị DRY_RUN / demo. Tư vấn pháp lý nếu live.

---

## 13. Micro Phases

### Phase 0: Foundation

| File | Nội dung |
|------|---------|
| `config.py` | All config, unified thresholds, SMART KPIs |
| `account_adapter.py` | Runtime symbol_info, lot calc (floor, skip if < min) |
| `data_fetcher.py` | MT5 multi-TF, rate limiter |
| `utils.py` | mt5_call_with_timeout |
| `.env.template` | Credentials |
| `requirements.txt` | Dependencies |
| `tests/test_account_adapter.py` | Mismatch, lot calc, floor rounding |
| `tests/test_config.py` | Config ranges |

Checkpoint: `pytest tests/test_account_adapter.py tests/test_config.py -v`

---

### Phase 1: Quant Engine

| File | Nội dung |
|------|---------|
| `quant_math.py` | GK, Parkinson, ensemble_vol, semi_dev, obv_flow (tick-quality discounted), adx, rsi, atr, ema_cross, price_vs_ema, candle_structure, volume_anomaly (tick-quality discounted), tick_quality_score |
| `tests/test_quant_math.py` | All indicators + tick quality |

Checkpoint: `pytest tests/test_quant_math.py -v`

---

### Phase 2: Fuzzy Brain + Cluster Engine

| File | Nội dung |
|------|---------|
| `fuzzy_brain.py` | 5-input quality scorer, 18 rules |
| `cluster_engine.py` | 4-dim direction scorer |
| `tests/test_fuzzy_brain.py` | Quality output, not direction |
| `tests/test_cluster_engine.py` | Direction output, zero-overlap audit |

Checkpoint: `pytest tests/test_fuzzy_brain.py tests/test_cluster_engine.py -v`

---

### Phase 3: Risk + Execution + Safety

| File | Nội dung |
|------|---------|
| `risk_manager.py` | Multi-tier risk, uses AccountAdapter |
| `mt5_execution.py` | Market orders, rate-limited |
| `position_manager.py` | 3-step trailing, 2s poll |
| `veto_filter.py` | Session spread, bar spread for BT |
| `health_check.py` | Tick freshness, hourly recalibrate |
| `news_filter.py` | Calendar API, fail-safe |
| `state_machine.py` | FSM 6 states, DISCONNECTED safe |
| `tests/test_risk_manager.py` | Lot skip, tier selection |
| `tests/test_state_machine.py` | State transitions, disconnect |
| `tests/test_health_check.py` | Tick freshness, offset |

Checkpoint: `pytest tests/ -v` then DRY_RUN cycle

---

### Phase 4: Orchestrator

| File | Nội dung |
|------|---------|
| `http_daemon.py` | Background HTTP, immutable snapshots, join on stop |
| `main.py` | Single-thread loop, candle-sync, 2s trailing |
| `trade_logger.py` | JSONL + symbol_info snapshot |

Checkpoint: DRY_RUN 3h. Verify trailing 2s, signal at :00/:30, no hang.

---

### Phase 5: Backtester

| File | Nội dung |
|------|---------|
| `backtest/__init__.py` | Exports |
| `backtest/engine.py` | Same code path, bar spread veto, SpreadModel, SlippageModel |
| `backtest/walk_forward.py` | IS/OOS concat aggregate, worst-window metrics |
| `backtest/report.py` | Metrics + equity curve CSV |
| `run_backtest.py` | CLI + walk-forward mode |
| `scripts/fetch_history.py` | 12 months download |
| `scripts/record_spread.py` | 2 weeks live spread recording |

Checkpoint: walk-forward 5 windows. OOS aggregate PF>1.2, WR>55%, DD<15%.

---

### Phase 6: Adaptive + Polish

| File | Nội dung |
|------|---------|
| `adaptive_engine.py` | Min 100 trades, bounded, decayed, auto-revert |
| `run_bot.py` | Production launcher |
| `START_BOT.bat` | Windows launcher |

Checkpoint: Full test suite. 24h DRY_RUN. 1 week demo.

---

## 14. File Structure

```
GoldTrader5/
    config.py
    account_adapter.py
    data_fetcher.py
    quant_math.py
    fuzzy_brain.py
    cluster_engine.py
    veto_filter.py
    health_check.py
    risk_manager.py
    mt5_execution.py
    position_manager.py
    news_filter.py
    state_machine.py
    http_daemon.py
    trade_logger.py
    adaptive_engine.py
    utils.py
    main.py
    run_bot.py
    run_backtest.py
    START_BOT.bat
    .env.template
    requirements.txt
    backtest/
        __init__.py
        engine.py
        walk_forward.py
        report.py
    scripts/
        fetch_history.py
        record_spread.py
    data/
        spread_profile.csv
    models/
        adaptive_state.json
    logs/
    tests/
        test_account_adapter.py
        test_config.py
        test_quant_math.py
        test_fuzzy_brain.py
        test_cluster_engine.py
        test_risk_manager.py
        test_state_machine.py
        test_health_check.py
        test_execution.py
```

---

## 15. Fix Registry (41 total)

| # | Fix | Sev | Category |
|---|-----|-----|----------|
| F1 | Data Leakage: zero overlap Fuzzy/Cluster | R | Architecture |
| F2 | Term Structure giả: xóa bỏ | R | Logic |
| F3 | MT5 Thread Crash: single-thread | R | Thread |
| F4 | Backtest mù micro: scoring OHLCV-only | R | Backtest |
| F5 | Macro Static Bias: daily gate | R | Logic |
| F6 | Account confusion: AccountAdapter | R | Capital |
| F7 | State Machine thiếu: FSM 6 states | R | Architecture |
| F8 | Fail-safe thiếu: HealthCheck | R | Safety |
| F9 | Spread threshold inconsistent: unified 2.0x | Y | Config |
| F10 | tick_volume not real volume: renamed documented | Y | Data |
| F11 | Walk-forward missing: IS/OOS rolling | R | Backtest |
| F12 | Exness ToS: rate limit logging | Y | Compliance |
| F13 | Hardcoded pip/point: runtime symbol_info | R | Capital |
| F14 | tick_volume spam spread: tick quality filter | R | Data |
| F15 | Spread backtest optimistic: record real spread | R | Backtest |
| F16 | Risk 1.5pct too high: 1.0pct base | Y | Capital |
| F17 | MT5 call hang: timeout 5s | R | Thread |
| F18 | MacroGate low edge: default OFF | Y | Config |
| F19 | 3 months too little: min 6 months | Y | Backtest |
| F20 | Adaptive overfit: bounded decay revert | R | Learning |
| F21 | Spread median global: per-session p80 | Y | Data |
| F22 | Volume clamping trap: skip if lot < min | R | Capital |
| F23 | MT5 timestamp bar open: heartbeat approach | R | Logic |
| F24 | HTTP blocking trailing: background daemon | R | Thread |
| F25 | Disconnected deadlock: wait reconnect flow | R | State |
| F26 | Simpsons Paradox: concat OOS trades | R | Statistics |
| F27 | Float rounding: dynamic decimals from step | Y | Execution |
| F28 | Backtest veto disabled: bar spread column | Y | Backtest |
| F29 | Rounding UP risk: floor (math.floor) | Y | Capital |
| F30 | Time offset drift: replaced by heartbeat (F36) | Y | Logic |
| F31 | Cross-thread mutable: immutable snapshots | Y | Thread |
| F32 | Bar spread minimum: x1.5 multiplier | Y | Backtest |
| F33 | Kill-switch only after 50: circuit breakers cover early | Y | Safety |
| F34 | HttpDaemon no join: join timeout 5 | G | Cleanup |
| F35 | Walk-forward only aggregate: add worst-window metrics | G | Reporting |
| F36 | Weekend time-bomb: heartbeat replaces offset (supersedes F23/F30) | R | Logic |
| F37 | Lot decimals hardcoded 2: dynamic from volume_step | Y | Execution |
| F38 | Micro-trailing ban: MIN_TRAIL_STEP_POINTS=20 | R | Compliance |
| F39 | Price not normalized: normalize_price(digits) | R | Execution |
| F40 | HTTP requests no timeout: mandatory timeout=10 | Y | Thread |
| F41 | Candle double-fire: dedup by candle time | Y | Logic |

R = Red/Critical, Y = Yellow/Medium, G = Green/Low

---

## 16. Verification Sequence

```mermaid
graph LR
    T1["Unit Tests 9 files"] --> T2["Zero Overlap Audit"]
    T2 --> T3["Single Backtest debug"]
    T3 --> T4["Walk-Forward 5 windows OOS"]
    T4 --> T5["DRY_RUN 24h"]
    T5 --> T6["Demo 1 week"]
    T6 --> T7["Live 50pct lot 2 weeks"]
```

### Build Order

```mermaid
graph LR
    P0["P0 Foundation"] --> P1["P1 Quant"]
    P1 --> P2["P2 Fuzzy Cluster"]
    P2 --> P3["P3 Risk Execution Safety"]
    P3 --> P4["P4 Orchestrator"]
    P4 --> P5["P5 Backtester"]
    P5 --> P6["P6 Adaptive Polish"]
```

KHÔNG chuyển phase khi test chưa pass.
