# Multi-Layer Adaptive Fuzzy Trading System - XAU/USD M5

## Goal
Xây dựng hệ thống giao dịch Fuzzy Logic đa lớp cho cặp XAU/USD trên khung M5, sử dụng Ensemble Volatility 5 thành phần, GARCH, và ANFIS để tự động đặt lệnh Limit Order.

## Dữ liệu đầu vào
- **File**: `xauusd_m5.csv` — 10,001 dòng M5 (2026-01-26 → 2026-03-17)
- **Columns**: `time, open, high, low, close, tick_volume, spread, real_volume`
- **Giá vùng**: ~5000-5100 USD/oz

## Tech Stack
- `pandas`, `numpy` — Xử lý dữ liệu
- `scikit-fuzzy` — Fuzzy Inference System
- `arch` — GARCH volatility forecast
- `MetaTrader5` (Live) / CSV (Backtest)

---

## PHASE 1: Data & Indicators
**Files**: `data_module.py`, `indicator_module.py`

### Task 1.1: `data_module.py`
- [ ] Load CSV với `pd.read_csv()`, parse `time` thành datetime index
- [ ] Validate columns: OHLCV bắt buộc, drop NaN
- [ ] Hàm `load_csv(path) -> pd.DataFrame`
- [ ] Hàm `load_mt5_live(symbol, timeframe, bars) -> pd.DataFrame` (stub cho live)
- [ ] `if __name__ == '__main__'`: load CSV, in shape + head + tail
- **Verify**: `cmd /c python data_module.py` → in ra 10001 rows, dtypes đúng

### Task 1.2: `indicator_module.py`
- [ ] **Bollinger Bands** (period=20, std=2.0) → `bb_upper, bb_middle, bb_lower`
- [ ] **RSI** (period=14) → `rsi`
- [ ] **Stochastic** (%K=14, %D=3) → `stoch_k, stoch_d`
- [ ] **ATR-14** (short) → `atr_short`
- [ ] **ATR-50** (long) → `atr_long`
- [ ] **Rolling StdDev** (period=20) → `rolling_std`
- [ ] **Parkinson Volatility** → `parkinson_vol`
  - Formula: `sqrt(1/(4*N*ln2) * sum(ln(H/L)^2))`
- [ ] **Garman-Klass Volatility** → `garman_klass_vol`
  - Formula: `0.5*ln(H/L)^2 - (2*ln2-1)*ln(C/O)^2`
- [ ] **Ensemble Volatility** — weighted average 5 thành phần:
  ```
  ATR-14: 0.35 | ATR-50: 0.20 | StdDev: 0.15 | Parkinson: 0.15 | Garman-Klass: 0.15
  ```
- [ ] **GARCH(1,1)** forecast → `garch_forecast` (dùng thư viện `arch`)
- [ ] `if __name__ == '__main__'`: load data → tính tất cả indicators → in sample values
- **Verify**: `cmd /c python indicator_module.py` → không NaN ở cuối, giá trị hợp lý

---

## PHASE 2: Fuzzy Logic Engine
**File**: `fuzzy_module.py`

### Task 2.1: Định nghĩa Fuzzy Variables
- [ ] **Input 1 — RSI**: 3 MFs (oversold, neutral, overbought)
  - oversold: trimf [0, 0, 35]
  - neutral: trimf [25, 50, 75]
  - overbought: trimf [65, 100, 100]
- [ ] **Input 2 — Stochastic %K**: 3 MFs (oversold, neutral, overbought)
  - oversold: trimf [0, 0, 25]
  - neutral: trimf [15, 50, 85]
  - overbought: trimf [75, 100, 100]
- [ ] **Input 3 — BB Position**: 3 MFs (below_lower, inside, above_upper)
  - Tính `bb_position = (close - bb_lower) / (bb_upper - bb_lower)` → scale [0, 1]
- [ ] **Output — Signal**: 5 MFs (strong_sell, sell, hold, buy, strong_buy)
  - Range [-100, 100]

### Task 2.2: Fuzzy Rules (Mean Reversion)
- [ ] Rule 1: RSI=oversold AND Stoch=oversold AND BB=below_lower → **strong_buy**
- [ ] Rule 2: RSI=oversold AND Stoch=oversold → **buy**
- [ ] Rule 3: RSI=overbought AND Stoch=overbought AND BB=above_upper → **strong_sell**
- [ ] Rule 4: RSI=overbought AND Stoch=overbought → **sell**
- [ ] Rule 5: RSI=neutral AND Stoch=neutral → **hold**
- [ ] Thêm 4-6 rules bổ sung cho edge cases
- [ ] Consensus threshold: chỉ trade khi |signal| > 80

### Task 2.3: Defuzzification
- [ ] Method: centroid
- [ ] Hàm `compute_fuzzy_signal(rsi, stoch_k, bb_position) -> float [-100, 100]`
- [ ] `if __name__ == '__main__'`: test với mock data (RSI=25, Stoch=15, BB=0.1 → expect strong_buy)
- **Verify**: `cmd /c python fuzzy_module.py` → output hợp lý cho các kịch bản test

---

## PHASE 3: ANFIS Risk Management
**File**: `anfis_risk_module.py`

### Task 3.1: GARCH-driven Weight Adaptation
- [ ] Nhận `garch_forecast` từ indicator_module
- [ ] Phân loại regime volatility:
  - **Calm**: GARCH < percentile 30 → favor ATR-50, StdDev (long-term)
  - **Normal**: percentile 30-70 → balanced weights
  - **Shock**: GARCH > percentile 70 → shift 75% weight sang ATR-14 (reactive)
  - **Black Swan**: GARCH > percentile 95 → **CIRCUIT BREAKER** (disable trading)
- [ ] Hàm `adapt_ensemble_weights(garch_value, historical_garch) -> dict[str, float]`

### Task 3.2: Dynamic Stoploss
- [ ] SL = Adapted Ensemble Volatility × ATR Multiplier
- [ ] Calm: SL multiplier = 1.0× | Shock: SL multiplier = 1.5×
- [ ] Min SL = 40 pips, Max SL = 500 pips (safety clamps)
- [ ] Hàm `calculate_dynamic_sl(ensemble_vol, regime) -> float`

### Task 3.3: Position Sizing
- [ ] Lot = (Account Risk % × Balance) / (SL in pips × Pip Value)
- [ ] Risk%: Calm=0.5%, Normal=0.4%, Shock=0.3%
- [ ] Max lot = 0.50, Min lot = 0.01
- [ ] Hàm `calculate_lot_size(balance, sl_pips, regime) -> float`

### Task 3.4: Test
- [ ] `if __name__ == '__main__'`: test 3 scenarios (calm, shock, black_swan)
- **Verify**: `cmd /c python anfis_risk_module.py` → SL và lot size hợp lý cho từng regime

---

## PHASE 4: Execution Engine
**File**: `execution_module.py`

### Task 4.1: Reverse Engineering — Future Limit Price
- [ ] Tính giá mà ở đó Fuzzy signal sẽ trigger BUY/SELL trên nến tiếp theo
- [ ] Dùng BB bands + RSI projection để estimate target price
- [ ] Hàm `calculate_limit_price(current_data, signal_type) -> float`

### Task 4.2: Order Management
- [ ] Hàm `place_limit_order(symbol, type, price, sl, tp, lot) -> dict`
- [ ] Hàm `modify_trailing_sl(order_id, new_sl) -> bool`
- [ ] Hàm `cancel_expired_orders(max_age_candles=3) -> int`

### Task 4.3: Momentum Decay / Circuit Breaker
- [ ] Nếu GARCH = Black Swan → cancel tất cả pending orders, không đặt mới
- [ ] Nếu 3 consecutive losses → pause 30 phút
- [ ] Hàm `check_circuit_breaker(garch_regime, trade_history) -> bool`

### Task 4.4: Test
- [ ] `if __name__ == '__main__'`: simulate order flow với mock data
- **Verify**: `cmd /c python execution_module.py` → orders hợp lý, circuit breaker hoạt động

---

## PHASE 5: Integration & Orchestrator
**File**: `main.py`

### Task 5.1: Main Loop
- [ ] Load data (CSV hoặc MT5 live)
- [ ] Tính indicators → Fuzzy signal → Risk assessment → Order execution
- [ ] Loop mỗi 5 phút (M5 candle)
- [ ] Logging chi tiết mỗi quyết định

### Task 5.2: Logging & Monitoring
- [ ] File log: `logs/goldtrader6.log`
- [ ] Trade history: `logs/trade_history.csv`
- [ ] In console: regime, signal, lot size, SL/TP mỗi candle

### Task 5.3: Backtest Mode
- [ ] Iterate qua CSV data, simulate execution
- [ ] Track: Win Rate, Total P/L, Max Drawdown, Sharpe Ratio
- [ ] In summary report cuối backtest

### Task 5.4: Config
- [ ] File `config.py` chứa tất cả constants (weights, periods, thresholds)
- [ ] Dễ dàng toggle Backtest/Live mode

### Task 5.5: Test
- [ ] `if __name__ == '__main__'`: chạy backtest trên CSV data
- **Verify**: `cmd /c python main.py` → backtest report với metrics rõ ràng

---

## Dependency Graph

```
data_module.py ──→ indicator_module.py ──→ fuzzy_module.py
                         │                       │
                         ▼                       ▼
                  anfis_risk_module.py ←─────────┘
                         │
                         ▼
                  execution_module.py
                         │
                         ▼
                      main.py (orchestrator)
```

## Done When
- [ ] Mỗi module chạy độc lập với `if __name__ == '__main__'`
- [ ] Backtest trên 10,001 bars M5 không crash
- [ ] Fuzzy signal chỉ trigger khi consensus > 80%
- [ ] GARCH Black Swan → circuit breaker hoạt động
- [ ] Trade history được log đầy đủ
