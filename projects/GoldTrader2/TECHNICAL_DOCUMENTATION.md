# GoldTrader2 - Technical Documentation

> **Version:** 2.0 (Adaptive M5 Gold Grid Bot)
> **Symbol:** XAUUSD (Gold)
> **Primary Timeframe:** M5 (5-minute candles)
> **Platform:** MetaTrader 5 via Python API
> **Last Updated:** 2026-02-25

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Module Architecture & Dependencies](#2-module-architecture--dependencies)
3. [System Boot & Main Loop Flow](#3-system-boot--main-loop-flow)
4. [Trading Strategy Deep-Dive](#4-trading-strategy-deep-dive)
5. [Risk Management Mechanisms](#5-risk-management-mechanisms)
6. [Machine Learning & Regime Detection](#6-machine-learning--regime-detection)
7. [Online Learning & Adaptive Engine](#7-online-learning--adaptive-engine)
8. [Configuration Reference](#8-configuration-reference)
9. [Data Flow & Storage](#9-data-flow--storage)
10. [Deployment & Operations](#10-deployment--operations)

---

## 1. System Overview

GoldTrader2 là một **automated trading bot** giao dịch vàng (XAUUSD) trên nền tảng MetaTrader 5, kết hợp hai chiến thuật chính:

- **Grid Trading** (giao dịch lưới) — hoạt động tốt trong thị trường sideways
- **Trend Following** (theo xu hướng) — bắt sóng khi thị trường có trend mạnh

Bot sử dụng **Machine Learning** để nhận diện regime thị trường (SIDEWAYS vs TRENDING) và tự động chuyển đổi chiến thuật phù hợp. Hệ thống có khả năng **tự học liên tục** từ kết quả giao dịch thực tế để tối ưu hóa tham số.

```
┌─────────────────────────────────────────────────────────────────┐
│                    GOLDTRADER2 SYSTEM                           │
│                                                                 │
│  ┌──────────┐  ┌──────────────┐  ┌────────────────────────────┐│
│  │  MT5     │  │  ML Regime   │  │  Online Learning Engine    ││
│  │ Terminal │◄─┤  Predictor   │◄─┤  (Volatility + SAC + PER) ││
│  │ (Broker) │  │  (V1/V2)     │  │                            ││
│  └────┬─────┘  └──────┬───────┘  └────────────┬───────────────┘│
│       │               │                       │                 │
│       ▼               ▼                       ▼                 │
│  ┌──────────┐  ┌──────────────┐  ┌────────────────────────────┐│
│  │ MT5      │  │  Strategy    │  │  Adaptive Parameter Engine ││
│  │ Executor │◄─┤  Logic       │◄─┤  (Trade History Analysis)  ││
│  │          │  │  (Grid + TF) │  │                            ││
│  └──────────┘  └──────┬───────┘  └────────────────────────────┘│
│                       │                                         │
│       ┌───────────────┼───────────────┐                         │
│       ▼               ▼               ▼                         │
│  ┌──────────┐  ┌──────────────┐  ┌──────────┐                  │
│  │  Risk    │  │  News        │  │  Basket  │                  │
│  │  Manager │  │  Filter      │  │  Manager │                  │
│  └──────────┘  └──────────────┘  └──────────┘                  │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  Infrastructure Layer                                     │   │
│  │  ┌────────────┐ ┌──────────────┐ ┌─────────────────────┐│   │
│  │  │ State Mgr  │ │ Cloud Report │ │ Trade History Logger ││   │
│  │  │ (JSON)     │ │ (Supabase)   │ │ (CSV + JSONL)       ││   │
│  │  └────────────┘ └──────────────┘ └─────────────────────┘│   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

---

## 2. Module Architecture & Dependencies

### 2.1 Module Dependency Map

```
                          ┌──────────────┐
                          │   run_bot.py │ ◄── Entry point (Watchdog wrapper)
                          │   (290 lines)│
                          └──────┬───────┘
                                 │
                          ┌──────▼───────┐
                          │   main.py    │ ◄── Core orchestrator
                          │ (1,529 lines)│
                          └──┬───┬───┬───┘
             ┌───────────────┘   │   └───────────────┐
             ▼                   ▼                   ▼
    ┌────────────────┐  ┌───────────────┐  ┌─────────────────┐
    │ strategy_logic │  │ execution_mt5 │  │  data_provider  │
    │  (2,719 lines) │  │ (2,207 lines) │  │  (676 lines)    │
    │  GridStrategy  │  │  MT5Executor  │  │  DataProvider   │
    └───┬────┬───────┘  └───────────────┘  └─────────────────┘
        │    │                                      │
        │    └──────────────┐                       │
        ▼                   ▼                       ▼
┌──────────────┐  ┌─────────────────┐     ┌──────────────────┐
│ risk_manager │  │  ml_regime.py   │     │   config.py      │
│ (406 lines)  │  │ (2,042 lines)   │     │  (711 lines)     │
│ RiskManager  │  │ MLRegimePredict+│     │ All parameters   │
└──────────────┘  │ VolatilityEnsem │     └──────────────────┘
                  └────────┬────────┘              ▲
                           │                       │
                  ┌────────▼────────┐     ┌────────┴─────────┐
                  │ ml_regime_v2.py │     │    utils.py      │
                  │  (332 lines)    │     │  (518 lines)     │
                  │ LightGBM V2    │     │  Helpers/Time/   │
                  └─────────────────┘     │  Sessions/Pips   │
                                          └──────────────────┘

    ┌──────────────────┐  ┌────────────────────┐  ┌──────────────────┐
    │ learning_engine  │  │ online_learning_   │  │  news_filter.py  │
    │  (2,641 lines)   │  │ engine.py          │  │  (317 lines)     │
    │ LearningEngine + │  │ (966 lines)        │  │  NewsFilter      │
    │ AdaptiveParam    │  │ OnlineVolLearner + │  └──────────────────┘
    │ Engine           │  │ SAC + PER + Meta   │
    └──────────────────┘  └────────────────────┘

    ┌──────────────────┐  ┌────────────────────┐  ┌──────────────────┐
    │ state_manager.py │  │ cloud_reporter.py  │  │ trade_history_   │
    │  (551 lines)     │  │  (798 lines)       │  │ logger.py        │
    │  StateManager    │  │  CloudReporter     │  │ (624 lines)      │
    └──────────────────┘  │  (Supabase)        │  │ TradeHistLogger  │
                          └────────────────────┘  └──────────────────┘

    ┌──────────────────┐  ┌────────────────────┐
    │ basket_manager   │  │ backtester_engine  │
    │  (209 lines)     │  │  (652 lines)       │
    │  BasketManager   │  │  Backtester        │
    └──────────────────┘  └────────────────────┘
```

### 2.2 Module Descriptions

| Module | Class/Role | Mô tả |
|--------|-----------|-------|
| `run_bot.py` | BotWatchdog | Wrapper chạy bot, tắt Quick Edit Mode trên Windows, tự động restart khi crash |
| `main.py` | Orchestrator | Điểm vào chính. Khởi tạo tất cả component, chạy main trading loop |
| `config.py` | Configuration | 711 dòng config tập trung cho toàn hệ thống |
| `strategy_logic.py` | GridStrategy | Engine giao dịch core: Grid trading + Trend Following logic |
| `execution_mt5.py` | MT5Executor, ManualOrderProtector | Bridge giao tiếp MT5: đặt/sửa/đóng lệnh, retry logic |
| `data_provider.py` | DataProvider | Lấy dữ liệu OHLCV từ MT5, tính indicator (ATR, RSI, EMA, ADX, Hurst, BB, Z-Score, Stochastic) |
| `risk_manager.py` | RiskManager | Position sizing, compounding, de-leverage, equity stop |
| `ml_regime.py` | MLRegimePredictor, VolatilityEnsemble | Dự đoán regime (SIDEWAYS/TRENDING) bằng RandomForest; Ensemble ước lượng volatility |
| `ml_regime_v2.py` | MLRegimePredictorV2 | Phiên bản V2 dùng LightGBM thay RandomForest |
| `learning_engine.py` | LearningEngine, AdaptiveParameterEngine | Auto-retrain ML model; Phân tích trade history → auto-tune bot parameters |
| `online_learning_engine.py` | OnlineVolatilityLearner, SACParameterOptimizer, PrioritizedReplayBuffer, MetaController | Học trực tuyến: cập nhật trọng số volatility, SAC optimizer, Priority Experience Replay |
| `news_filter.py` | NewsFilter | Lọc tin tức kinh tế high-impact (NFP, FOMC, CPI...) → pause tạo lệnh mới |
| `state_manager.py` | StateManager | Lưu trạng thái bot persisted (regime, TF tickets, grid update timestamps) — survive restart |
| `cloud_reporter.py` | CloudReporter | Đồng bộ real-time với Supabase dashboard: trạng thái, positions, trades |
| `trade_history_logger.py` | TradeHistoryLogger | Ghi log giao dịch đã đóng vào CSV + JSONL cho phân tích |
| `basket_manager.py` | BasketManager | Quản lý đóng nhóm positions khi tổng profit đạt target |
| `backtester_engine.py` | Backtester | Backtest engine dùng chung strategy_logic, mô phỏng spread/slippage/commission |
| `utils.py` | Helpers | Logging setup, timezone detection, session management, pip calculations |
| `fetch_history.py` | Data Downloader | Tool tải dữ liệu lịch sử M1 từ MT5 cho backtest |

---

## 3. System Boot & Main Loop Flow

### 3.1 Boot Sequence

```
┌──────────────────────────────────────────────────────────┐
│                    BOOT SEQUENCE                          │
├──────────────────────────────────────────────────────────┤
│                                                          │
│  1. run_bot.py                                           │
│     ├── Disable Windows Quick Edit Mode                  │
│     ├── Set console title                                │
│     └── Start BotWatchdog → spawn main.py subprocess     │
│                                                          │
│  2. main.py → run_live_mode()                            │
│     ├── Load .env (Supabase credentials)                 │
│     ├── Init OnlineLearningEngine (if enabled)           │
│     │   └── Load saved models from /models/              │
│     ├── Init MT5Executor → connect to MT5 terminal       │
│     ├── Init DataProvider (LIVE mode)                     │
│     ├── Init RiskManager (balance from config)            │
│     ├── Init MLRegimePredictor (V1 or V2 via factory)    │
│     ├── Init GridStrategy (risk_manager, ml_predictor)   │
│     ├── Init NewsFilter                                  │
│     ├── Init LearningEngine                              │
│     ├── Init BasketManager                               │
│     ├── Init ManualOrderProtector                        │
│     ├── Auto-detect broker timezone                      │
│     ├── Cancel all stale pending orders                  │
│     ├── Sync trade history from MT5 (7 days back)        │
│     ├── Update RiskManager with actual MT5 balance       │
│     ├── Check if ML model needs retrain                  │
│     ├── Init StateManager → restore persistent state     │
│     ├── Init CloudReporter → start background thread     │
│     ├── Load AdaptiveParameterEngine                     │
│     └── Enter Main Trading Loop ──────────────────►      │
│                                                          │
└──────────────────────────────────────────────────────────┘
```

### 3.2 Main Trading Loop (5-second cycle)

```
┌─────────────────────────────────────────────────────────────────────┐
│                     MAIN LOOP (every ~5 seconds)                     │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  ┌─ PHASE 1: DATA & REGIME ─────────────────────────────────────┐  │
│  │  1. Check MT5 connection (reconnect if lost)                  │  │
│  │  2. Fetch M5 data (500 bars ≈ 42 hours)                      │  │
│  │  3. Calculate ALL indicators (ATR, RSI, EMA, ADX, BB, etc.)   │  │
│  │  4. Fast Regime Check (every 60 iterations = 5 min):          │  │
│  │     └─ Detect STRONG_TREND or PENDING_BREAKOUT → force update │  │
│  │  5. Full ML Update (every 5 min):                             │  │
│  │     ├─ update_grid_params_from_ml() → regime + ATR prediction │  │
│  │     ├─ Track prediction for accuracy monitoring               │  │
│  │     ├─ Apply adaptive multipliers from trade feedback         │  │
│  │     ├─ Fetch M30 data → MTF confluence filter                 │  │
│  │     ├─ Recalculate grid levels around current price           │  │
│  │     └─ DRIFT KILL SWITCH check → halt if model diverged      │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─ PHASE 2: RISK CHECKS ───────────────────────────────────────┐  │
│  │  1. Update balance from MT5 account info                      │  │
│  │  2. Check EQUITY STOP LOSS (25% from initial)                 │  │
│  │     └─ If triggered: close ALL positions → EXIT with code 10  │  │
│  │  3. Check Daily Loss Limit (3% circuit breaker)               │  │
│  │  4. Check News Filter → pause new orders only                 │  │
│  │  5. Check Market Open & Trading Session                       │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─ PHASE 3: POSITION MANAGEMENT ───────────────────────────────┐  │
│  │  1. Sync MT5 positions → update MFE/MAE tracking              │  │
│  │  2. Retry unprotected positions (add SL/TP if failed before)  │  │
│  │  3. Protect manual orders (ManualOrderProtector)              │  │
│  │  4. Detect closed positions → log trade + learn               │  │
│  │  5. Check BREAKEVEN trigger (move SL to entry + lock pips)    │  │
│  │  6. Apply TRAILING STOP (Grid: simple / TF: 3-step ATR)      │  │
│  │  7. Check TF Exit (regime change, trend reversal, max loss)   │  │
│  │  8. Check Basket Close Signal (combined profit target)        │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─ PHASE 4: SIGNAL GENERATION & EXECUTION ─────────────────────┐  │
│  │  1. Check Near-Fill orders (convert pending → market)         │  │
│  │  2. Cancel stale pending orders                               │  │
│  │  3. Generate GRID Entry Signals:                              │  │
│  │     ├─ Only in SIDEWAYS regime (configurable)                 │  │
│  │     ├─ RSI filter (BUY < 40, SELL > 60)                       │  │
│  │     ├─ MTF confluence filter (M30 trend alignment)            │  │
│  │     ├─ Session-specific limits (max positions, multipliers)   │  │
│  │     └─ Smart Gap (Z-Score based grid expansion)               │  │
│  │  4. Generate TREND FOLLOW Signals:                            │  │
│  │     ├─ Only in TRENDING/STRONG_TREND regime                   │  │
│  │     ├─ Pullback entry (RSI) or Momentum entry (ADX > 35)     │  │
│  │     ├─ MTF confirmation (M30 trend alignment)                 │  │
│  │     └─ Strong Signal Override (bypass MTF if extreme signal)  │  │
│  │  5. Execute orders via MT5Executor                            │  │
│  │     ├─ Calculate lot size (risk-based position sizing)        │  │
│  │     ├─ ATR-based SL/TP (dynamic, not fixed pips)             │  │
│  │     └─ Retry logic with exponential backoff                   │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
│  ┌─ PHASE 5: HOUSEKEEPING ──────────────────────────────────────┐  │
│  │  1. Cloud sync to Supabase (every 10 seconds)                 │  │
│  │  2. Periodic trade history sync from MT5 (every 30 iterations)│  │
│  │  3. Save persistent state (every 20 iterations)               │  │
│  │  4. Periodic ML retrain check (every 1 hour)                  │  │
│  │  5. Sleep 5 seconds → next iteration                          │  │
│  └───────────────────────────────────────────────────────────────┘  │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 4. Trading Strategy Deep-Dive

### 4.1 Dual Strategy Architecture

Bot vận hành hai chiến thuật **độc lập** tùy theo regime thị trường:

```
                    ┌─────────────────┐
                    │  ML Regime      │
                    │  Detection      │
                    │  (ADX-based)    │
                    └────────┬────────┘
                             │
              ┌──────────────┼──────────────┐
              ▼              ▼              ▼
      ┌───────────┐  ┌────────────┐  ┌───────────────┐
      │ SIDEWAYS  │  │ MILD_TREND │  │ TRENDING/     │
      │ ADX < 20  │  │ ADX 20-25  │  │ STRONG_TREND  │
      │           │  │            │  │ ADX 25-40+    │
      └─────┬─────┘  └──────┬─────┘  └───────┬───────┘
            │               │                 │
            ▼               ▼                 ▼
      ┌───────────┐  ┌────────────┐  ┌───────────────┐
      │  GRID     │  │ GRID       │  │ TREND FOLLOW  │
      │  TRADING  │  │ (cautious) │  │ (pullback/    │
      │  (active) │  │ or paused  │  │  momentum)    │
      └───────────┘  └────────────┘  └───────────────┘
```

### 4.2 Grid Trading Strategy

**Nguyên lý:** Khi thị trường đi ngang (sideways), giá có xu hướng **mean-revert** — dao động quanh một giá trung bình. Grid trading đặt lệnh BUY bên dưới và SELL bên trên giá hiện tại, kiếm lời từ mỗi dao động.

```
Grid Structure (ATR-based dynamic):
                                          
  SELL_LIMIT ──── Price + 2×step ─────── TP ←────┐
  SELL_LIMIT ──── Price + 1×step ─────── TP ←──┐ │
  ═══════════════ Current Price ═══════════     │ │
  BUY_LIMIT  ──── Price - 1×step ─────── TP ←──┘ │
  BUY_LIMIT  ──── Price - 2×step ─────── TP ←────┘
                                          
  Grid Step = ATR × 0.4 (dynamic, range: 25-120 pips)
  SL        = ATR × 0.8 (range: 40-150 pips)  
  TP        = ATR × 1.0 (range: 50-200 pips)
  R:R ratio ≈ 1:1.25
```

**Entry Filters cho Grid:**
- **RSI Filter:** BUY khi RSI < 40, SELL khi RSI > 60 (tránh trade ngược chiều)
- **MTF Confluence:** Kiểm tra xu hướng M30 bằng EMA25
- **Smart Gap:** Khi |Z-Score| > 1.0, grid tự mở rộng bước nhảy (tránh bắt dao rơi)
- **Session Limits:** Mỗi phiên có max_positions và multiplier riêng
- **News Filter:** Tạm dừng tạo lệnh mới 30' trước / 15' sau tin high-impact

**Near-Fill Mechanism:** Khi giá tiến gần pending order (ATR × 0.06 ≈ 4-15 pips), tự động chuyển thành market order để không bỏ lỡ cơ hội do spread giãn.

### 4.3 Trend Following Strategy

**Nguyên lý:** Khi ADX > 25-30, thị trường có xu hướng mạnh. Bot mở position theo hướng trend, dùng **trailing stop** nhiều bước để "let profits run".

**Entry Conditions:**
1. **Pullback Entry:** RSI < 45 trong uptrend (BUY), RSI > 55 trong downtrend (SELL)
2. **Momentum Entry:** ADX > 35 → vào lệnh ngay không cần pullback
3. **Strong Signal Override:** Nếu ADX ≥ 45 hoặc |DI+ - DI-| ≥ 25 → bypass MTF conflict (giảm lot 50%)

**Exit: ATR-based Multi-Step Trailing:**
```
┌─────────────────────────────────────────────────────────┐
│          TF TRAILING STOP SYSTEM (Pure Trailing)         │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  Step 0 - BREAKEVEN:                                    │
│    Activation: ATR × 0.15  (16-38 pips)                 │
│    Lock:       ATR × 0.06  (7-15 pips)                  │
│                                                         │
│  Step 1 - INITIAL TRAILING:                             │
│    Activation: ATR × 0.30  (33-76 pips)                 │
│    Distance:   ATR × 0.15  (16-38 pips)                 │
│                                                         │
│  Step 2 - MEDIUM PROFIT:                                │
│    Activation: ATR × 0.80  (87-203 pips)                │
│    Distance:   ATR × 0.12  (13-30 pips)                 │
│                                                         │
│  Step 3 - HIGH PROFIT (lock gains):                     │
│    Activation: ATR × 1.50  (164-381 pips)               │
│    Distance:   ATR × 0.08  (9-20 pips)                  │
│                                                         │
│  → As profit grows, trail distance TIGHTENS             │
│  → No fixed TP — trailing SL is the ONLY exit           │
└─────────────────────────────────────────────────────────┘
```

### 4.4 Basket Close

Khi tổng profit cùng hướng (BUY hoặc SELL) đạt target → đóng toàn bộ cluster:
- **Pip target:** ≥ 50 pips tổng cộng
- **Percent target:** ≥ 0.5% account balance
- Yêu cầu tối thiểu 2 positions cùng hướng

---

## 5. Risk Management Mechanisms

### 5.1 Multi-Layer Risk Architecture

```
┌─────────────────────────────────────────────────────────────┐
│              RISK MANAGEMENT LAYERS                          │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  Layer 1: POSITION SIZING                                   │
│  ├── Base Risk: 0.5% per trade (ultra-conservative)         │
│  ├── Formula: Lot = (Balance × Risk%) / (SL_pips × PipVal)  │
│  ├── Min lot: 0.01 (enforced)                               │
│  └── High-vol session: Risk × 0.7                           │
│                                                             │
│  Layer 2: DE-LEVERAGE                                       │
│  ├── Trigger: Balance ≥ 1.5× initial → reduce risk to 0.3% │
│  └── Profit Lock: Balance ≥ 1.8× initial → lock profits    │
│                                                             │
│  Layer 3: POSITION LIMITS                                   │
│  ├── Max Total: 5 positions (Grid + TF combined)            │
│  ├── Max Grid: 2 positions                                  │
│  ├── Max TF: 3 positions                                    │
│  ├── Max Pending: 2 orders                                  │
│  └── Session-specific overrides (NIGHT: 0 = disabled)       │
│                                                             │
│  Layer 4: EQUITY STOP LOSS                                  │
│  ├── Global: Stop at 25% loss from initial balance          │
│  ├── Profit Lock Stop: 40% drop from peak after lock        │
│  └── Action: Close ALL positions → EXIT (no restart)        │
│                                                             │
│  Layer 5: DAILY LOSS LIMIT (Circuit Breaker)                │
│  ├── Threshold: 3% of balance per day                       │
│  └── Action: Stop all trading for remainder of UTC day      │
│                                                             │
│  Layer 6: CONSECUTIVE LOSS PROTECTION                       │
│  ├── Grid: Pause 30 min after 3 consecutive losses          │
│  ├── TF: Pause 45 min after 2 consecutive losses            │
│  └── MILD_TREND: Pause 20 min after 3 consecutive losses    │
│                                                             │
│  Layer 7: DANGEROUS HOURS (Auto-Learned)                    │
│  ├── System analyzes trade history per hour                  │
│  ├── Blocks hours with consistent losses (probation system)  │
│  ├── Max 4 hours blocked simultaneously                      │
│  └── Auto-expire after 7 days                                │
│                                                             │
│  Layer 8: DRIFT KILL SWITCH                                 │
│  ├── Trigger: Actual/Predicted ATR ratio > 3.0              │
│  ├── Action: Halt new positions for 30 minutes              │
│  └── On resume: reduce lot size to 50%                       │
│                                                             │
│  Layer 9: TF FLOATING LOSS PROTECTION                       │
│  └── Close TF position if floating loss > 5% of balance     │
│                                                             │
│  Layer 10: SESSION-BASED RISK REDUCTION                     │
│  ├── NIGHT session: Trading completely disabled              │
│  ├── EU-US Overlap: Max 1 position, grid ×1.5               │
│  └── ASIA: Tight grid ×0.8, TP ×0.7                         │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 5.2 Position Management Flow

```
Position Lifecycle:
                                                    
  Signal → Lot Sizing → Place Order → Monitor → Exit
    │          │             │           │         │
    │          │             │           │         ├── SL Hit
    │          │             │           │         ├── TP Hit
    │          │             │           │         ├── Trailing Stop
    │          │             │           │         ├── Regime Change (TF)
    │          │             │           │         ├── Basket Close
    │          │             │           │         ├── Equity Stop
    │          │             │           │         └── Max Floating Loss
    │          │             │           │
    │          │             │           ├── Check Breakeven
    │          │             │           ├── Update Trailing SL
    │          │             │           ├── Track MFE/MAE
    │          │             │           └── Min Hold Time (60s)
    │          │             │
    │          │             ├── Market Order (near-fill)
    │          │             └── Pending Order (BUY/SELL LIMIT)
    │          │
    │          ├── Risk% × Balance / (SL × PipValue)
    │          ├── De-leverage check
    │          ├── Session multiplier
    │          └── Strong trend: ×0.5
    │
    ├── Grid Signal (SIDEWAYS)
    └── TF Signal (TRENDING)
```

---

## 6. Machine Learning & Regime Detection

### 6.1 ML Pipeline

```
┌───────────────────────────────────────────────────────────┐
│                    ML PIPELINE                             │
├───────────────────────────────────────────────────────────┤
│                                                           │
│  INPUT (Features from M5 data):                           │
│  ├── ATR-14, ATR-50 (volatility)                          │
│  ├── RSI-14 (momentum)                                    │
│  ├── ADX-14, +DI, -DI (trend strength/direction)          │
│  ├── EMA-200 (long-term trend)                            │
│  ├── Bollinger Band Width & Squeeze                       │
│  ├── Z-Score (mean reversion signal)                      │
│  ├── Hurst Exponent (H<0.45=mean-revert, H>0.55=trend)   │
│  ├── Fast ADX-7, Fast EMA-9, Medium EMA-21                │
│  ├── Stochastic %K, %D                                    │
│  └── Price Momentum (5-bar)                               │
│                                                           │
│  MODEL:                                                   │
│  ├── V1: RandomForest (default, R² ~0.35)                 │
│  └── V2: LightGBM (faster, R² ~0.22)                     │
│                                                           │
│  OUTPUT:                                                  │
│  ├── Predicted ATR (next 2 hours)                         │
│  └── Regime Classification:                               │
│      ├── SIDEWAYS       (ADX < 20)  → Grid Trading        │
│      ├── MILD_TREND     (ADX 20-25) → Grid with caution   │
│      ├── TRENDING       (ADX 25-40) → Trend Following     │
│      ├── STRONG_TREND   (ADX > 40)  → TF, reduced size    │
│      └── PENDING_BREAKOUT (BB squeeze + low vol)           │
│                                                           │
│  HYSTERESIS: Switch back to SIDEWAYS only when ADX < 18   │
│  DEBOUNCE: Hold regime for minimum 5 minutes              │
│  GRACE PERIOD: Wait 3 candles before exiting TF on change │
│                                                           │
└───────────────────────────────────────────────────────────┘
```

### 6.2 Volatility Ensemble (Thay thế ML ATR Prediction)

Do ML ATR prediction cho R² thấp (0.11), hệ thống dùng **Ensemble** gồm 5 estimator:

```
Ensemble Volatility = Σ(weight_i × measure_i)

┌──────────────────────────┬────────┬─────────────────────────────┐
│ Estimator                │ Weight │ Description                  │
├──────────────────────────┼────────┼─────────────────────────────┤
│ ATR-14 (Short-term)      │  0.35  │ Responsive, recent vol      │
│ ATR-50 (Long-term)       │  0.20  │ Stable, contextual baseline │
│ Rolling StdDev           │  0.15  │ Close-close volatility      │
│ Parkinson (H-L)          │  0.15  │ 5× more efficient than StdDev│
│ Garman-Klass (OHLC)      │  0.15  │ 7.4× more efficient         │
└──────────────────────────┴────────┴─────────────────────────────┘

Weights are ADAPTIVE — Online Learning updates based on prediction accuracy.
Regime-specific weighting: TRENDING favors Parkinson/GK (range-based).
```

### 6.3 Retrain Logic

- **Frequency:** Every 3 days (hoặc khi accuracy giảm, hoặc phát hiện drift)
- **Data Source:** Pure Live Training (live trade history) → fallback to M5 historical
- **Quality Gate:** Test R² ≥ 0.0, Train-Test R² gap ≤ 0.6
- **Safety:** Backup model trước khi retrain → rollback nếu model mới kém hơn

---

## 7. Online Learning & Adaptive Engine

### 7.1 Online Learning Layers

```
┌─────────────────────────────────────────────────────────┐
│           ONLINE LEARNING ARCHITECTURE                   │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  Layer 1: ONLINE VOLATILITY LEARNING  ← ACTIVE          │
│  ├── Update ensemble weights every 10 trades            │
│  ├── Inverse error weighting (Bayesian update)          │
│  ├── Regime-specific weights                            │
│  └── Learning rate: 0.05                                │
│                                                         │
│  Layer 2: SAC OPTIMIZER              ← DISABLED          │
│  ├── Soft Actor-Critic for parameter optimization       │
│  └── (Orphaned output, adds complexity)                 │
│                                                         │
│  Layer 3: PRIORITIZED EXPERIENCE REPLAY ← DISABLED      │
│  └── Built into SAC                                     │
│                                                         │
│  Layer 4: META-CONTROLLER            ← DISABLED          │
│  └── Auto-adjust RL weight                              │
│                                                         │
└─────────────────────────────────────────────────────────┘
```

### 7.2 AdaptiveParameterEngine

Phân tích `live_trade_history.csv` để auto-tune **tất cả** bot parameters:

- **Grid enabled/disabled per regime** (dựa trên win rate thực tế)
- **SELL trading enabled/disabled** (nếu SELL thua liên tục → tắt)
- **Session-specific lot multipliers** (phiên US thua → giảm lot)
- **Dangerous hours detection** (hệ thống probation 2-check confirm / 3-check unblock)
- **TF parameters:** ADX threshold, consecutive loss limit, pause duration
- **MFE/MAE Timing Analysis:** Tự chẩn đoán và sửa lỗi:
  - SL too tight (MFE > 30 pips nhưng vẫn thua) → mở rộng SL
  - Wrong direction (MFE < 5 pips) → thắt chặt RSI filter
  - Exit too early (MFE > 3× profit) → mở rộng trailing distance

---

## 8. Configuration Reference

### 8.1 Config Categories

| Category | Lines | Key Parameters |
|----------|-------|----------------|
| System Mode | 8-13 | `CURRENT_MODE` (LIVE/BACKTEST) |
| Account | 17-25 | `INITIAL_BALANCE`, MT5 credentials |
| Volatility Ensemble | 36-87 | Weights for 5 estimators, adaptive learning |
| Online Learning | 53-85 | Layer enables, learning rates, model paths |
| Drift Protection | 89-99 | Kill switch threshold (3.0), pause duration (30 min) |
| Cloud Reporting | 101-106 | Supabase sync interval (10s) |
| Risk Management | 108-132 | Risk% (0.5%), equity stop (25%), position limits |
| Grid Parameters | 134-163 | ATR multipliers for step/SL/TP, min/max bounds |
| Position Management | 175-197 | Breakeven (25 pips), trailing (40 pips activation) |
| Near Fill | 199-206 | Threshold (8 pips), check interval |
| ML Settings | 208-245 | Model version (V2), feature periods, retrain frequency |
| Regime Detection | 247-317 | ADX thresholds, Hurst, BB squeeze, RSI/Stochastic |
| MFE/MAE Timing | 321-336 | Auto-fix thresholds and increments |
| News Filter | 338-355 | Keywords, buffer (30min before / 15min after) |
| Trading Sessions | 357-446 | 5 sessions: ASIA, EUROPE, OVERLAP, US, NIGHT |
| Basket Close | 448-454 | Target: 50 pips or 0.5% balance |
| MTF Confluence | 456-463 | M30 EMA25, strict mode off |
| Smart Gap | 465-471 | Z-Score multiplier (0.3), max expansion (2.0) |
| Trend Following | 473-580 | ATR-based SL/trailing, pullback RSI, momentum entry |
| Dangerous Hours | 582-594 | Auto-learned, probation system |
| Adaptive Defaults | 596-624 | Parameters that AdaptiveEngine overrides |
| Backtest | 626-652 | Spread (4-8 pips), commission ($7/lot), slippage |

### 8.2 Session Configuration Detail

```
┌──────────┬───────────┬──────────┬──────────┬──────────┬──────────┐
│ Session  │   ASIA    │  EUROPE  │ EU-US    │   US     │  NIGHT   │
│          │  0-8 UTC  │  8-13    │ 13-17    │  17-22   │  22-24   │
├──────────┼───────────┼──────────┼──────────┼──────────┼──────────┤
│ Grid×    │   0.8     │   1.3    │   1.5    │   1.2    │   1.5    │
│ TP×      │   0.7     │   1.2    │   1.3    │   1.1    │   0.6    │
│ SL×      │   0.8     │   1.2    │   1.3    │   1.1    │   1.5    │
│ Max Pos  │   3       │   1      │   1      │   2      │   0      │
│ Trading  │   ✓       │   ✓      │   ✓      │   ✓      │   ✗      │
│ RSI Filt │   Off     │   On     │   Off    │   Off    │   On     │
│ Volatil. │   Low     │  Med-Hi  │  Highest │  Med-Hi  │  N/A     │
└──────────┴───────────┴──────────┴──────────┴──────────┴──────────┘
```

---

## 9. Data Flow & Storage

### 9.1 Data Files

```
GoldTrader2/
├── models/
│   ├── ml_regime_model.pkl          # V1 RandomForest model
│   ├── ml_regime_model_v2.pkl       # V2 LightGBM model
│   ├── ml_scaler.pkl                # Feature scaler
│   ├── online_volatility_learner.json  # Learned ensemble weights
│   ├── sac_optimizer.json           # SAC state (disabled)
│   ├── rl_optimizer.json            # Legacy RL state
│   ├── session_multipliers.json     # Learned session multipliers
│   └── strategy_registry.json       # Strategy metadata
│
├── logs/
│   ├── gold_grid_bot.log            # Main bot log (10MB rotating)
│   ├── live_trade_history.csv       # All closed trades (CSV)
│   ├── live_trade_history.jsonl     # All closed trades (JSONL)
│   ├── trade_summary.json           # Aggregate stats
│   └── dangerous_hours.json         # Auto-detected dangerous hours
│
├── data/
│   └── XAUUSDm_M1.csv              # Historical M1 data for backtest
│
├── trade_feedback.jsonl             # Learning engine feedback log
├── performance_tracking.jsonl       # Prediction accuracy tracking
├── regime_state.json                # Current regime cache
├── retrain_history.jsonl            # Model retrain log
├── bot_state.json                   # Persistent state (StateManager)
└── .env                             # Supabase credentials
```

### 9.2 External Connections

```
┌──────────┐  MT5 Protocol   ┌──────────────┐
│  Bot     │◄──────────────►│  MetaTrader5  │
│          │                 │  Terminal     │
│          │                 │  (Exness)     │
└────┬─────┘                 └──────────────┘
     │
     │  HTTPS REST API
     ├────────────────────►  Supabase (Cloud Dashboard)
     │
     │  HTTPS GET
     └────────────────────►  ForexFactory News API
                             (ff_calendar_thisweek.json)
```

---

## 10. Deployment & Operations

### 10.1 Entry Points

| Command | Mode | Description |
|---------|------|-------------|
| `python run_bot.py` | Live | Full wrapper: watchdog + auto-restart + Quick Edit fix |
| `python main.py --mode live` | Live | Direct live mode (no watchdog) |
| `python main.py --mode backtest --train-ml` | Backtest | Train ML model + run backtest |
| `START_BOT.bat` | Live | Windows shortcut for run_bot.py |

### 10.2 Exit Codes

| Code | Meaning | Auto-Restart? |
|------|---------|--------------|
| 0 | Normal exit | No |
| 1 | Error occurred | Yes |
| 10 | Equity stop triggered | **No** |
| 11 | User Ctrl+C | **No** |
| 12 | Intentional stop | **No** |
| 20 | MT5 connection lost | Yes |
| 99 | Unexpected crash | Yes |

### 10.3 Watchdog System

`run_bot.py` implements a watchdog that monitors bot output:
- **Timeout:** If no output for 600 seconds → kill and restart
- **Max restarts:** Unlimited (with exponential backoff)
- **Memory cleanup:** Force garbage collection between restarts
- **Exit codes 10, 11, 12:** Never trigger restart (intentional stops)

---

## Appendix: Key Trading Formulas

```
Lot Size = (Balance × Risk%) / (SL_pips × Pip_Value)
Pip Value = Volume × CONTRACT_SIZE × POINT  (XAUUSD: Vol × 100 × 0.01)
Grid Step = ATR_14 × 0.4  (clamped to 25-120 pips)
Stop Loss = ATR_14 × 0.8  (clamped to 40-150 pips for Grid)
Take Profit = ATR_14 × 1.0 (clamped to 50-200 pips for Grid)
Smart Gap = base_step × (1 + |Z-Score| × 0.3)  when |Z| > 1.0
Drawdown% = (Peak_Balance - Current_Balance) / Peak_Balance × 100
Risk/Reward ratio ≈ 1:1.25 for Grid, open-ended for TF (trailing)
```

---

*Document generated from codebase analysis on 2026-02-25.*
*Total codebase: ~14,400 lines of Python across 19 modules.*
