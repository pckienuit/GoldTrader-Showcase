# Adaptive M1 Gold Grid Bot

An algorithmic trading system for XAUUSD (Gold) on MetaTrader 5, featuring ML-driven dynamic grid spacing, multi-regime classification, and adaptive entry filters.

## Table of Contents

1. [Overview](#overview)
2. [System Requirements](#system-requirements)
3. [Installation](#installation)
4. [Configuration](#configuration)
5. [Usage](#usage)
6. [Module Descriptions](#module-descriptions)
7. [Risk Management](#risk-management)
8. [Troubleshooting](#troubleshooting)

## Overview

This system implements a grid trading strategy that dynamically adjusts parameters based on market conditions. Key components:

- ML-based volatility prediction (Random Forest/XGBoost)
- 5-state regime classification (SIDEWAYS, MILD_TREND, TRENDING, STRONG_TREND, PENDING_BREAKOUT)
- Adaptive entry filters (RSI, Z-Score, MTF confluence)
- Session-specific parameter tuning
- Unified codebase for backtesting and live execution

## System Requirements

- Python 3.8+
- MetaTrader 5 terminal (for live trading)
- Windows OS (MT5 requirement)
- Minimum 4GB RAM

## Installation

1. Clone or download the repository
2. Install dependencies:

```
pip install -r requirements.txt
```

3. Configure MT5 credentials in config.py (for live trading only)
4. Place historical data in data/XAUUSDm_M1.csv (for backtesting)

### Required Packages

```
pandas>=1.5.0
numpy>=1.23.0
scikit-learn>=1.1.0
MetaTrader5>=5.0.45
requests>=2.28.0
```

## Configuration

All parameters are centralized in config.py.

### Account Settings

| Parameter | Default | Description |
|-----------|---------|-------------|
| INITIAL_BALANCE | 10000.0 | Starting capital (USD) |
| MAGIC_NUMBER | 987654 | Order identifier |
| SYMBOL | XAUUSDm | Trading instrument |

### Risk Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| BASE_RISK_PERCENT | 0.5% | Risk per trade |
| DELEVERAGE_MULTIPLIER | 1.5 | Balance multiplier to trigger de-leverage |
| DELEVERAGE_RISK_PERCENT | 0.3% | Risk after de-leverage |
| EQUITY_STOP_LOSS_PERCENT | 20% | Global equity stop |
| MAX_CONCURRENT_POSITIONS | 2 | Maximum open positions |
| MAX_PENDING_ORDERS | 6 | Maximum pending orders |

### Grid Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| BASE_GRID_STEP_PIPS | 20 | Base grid spacing |
| MIN_GRID_STEP_PIPS | 10 | Minimum grid spacing |
| MAX_GRID_STEP_PIPS | 80 | Maximum grid spacing |
| BASE_TP_PIPS | 80 | Base take profit |

### Position Management

| Parameter | Default | Description |
|-----------|---------|-------------|
| BREAKEVEN_TRIGGER_PIPS | 10 | Profit to trigger BE |
| BREAKEVEN_LOCK_PIPS | 5 | Pips locked at BE |
| TRAILING_STOP_ACTIVATION_PIPS | 15 | Trailing activation |
| TRAILING_STOP_DISTANCE_PIPS | 8 | Trailing distance |

### Regime Detection

| Parameter | Default | Description |
|-----------|---------|-------------|
| REGIME_ADX_SIDEWAYS_MAX | 20 | ADX threshold for SIDEWAYS |
| REGIME_ADX_MILD_TREND_MAX | 25 | ADX threshold for MILD_TREND |
| REGIME_ADX_TRENDING_MAX | 40 | ADX threshold for TRENDING |
| REGIME_ADX_STRONG_TREND_MIN | 40 | ADX threshold for STRONG_TREND |
| HURST_MEAN_REVERSION_MAX | 0.45 | Hurst for mean reversion |
| HURST_TRENDING_MIN | 0.55 | Hurst for trending |

### Trading Sessions (UTC)

| Session | Hours | Grid Multiplier | TP Multiplier | Max Positions |
|---------|-------|-----------------|---------------|---------------|
| ASIA | 00:00-08:00 | 0.8 | 0.7 | 3 |
| EUROPE | 08:00-13:00 | 1.0 | 1.0 | 2 |
| EU-US OVERLAP | 13:00-17:00 | 1.5 | 1.3 | 1 |
| US | 17:00-22:00 | 1.2 | 1.1 | 2 |
| NIGHT | 22:00-00:00 | 0.9 | 0.8 | 2 |

## Usage

### Backtesting

```python
from backtester_engine import Backtester

bt = Backtester(initial_balance=10000)
bt.load_historical_data("data/XAUUSDm_M1.csv")
results = bt.run_backtest(start_date="2025-10-20", end_date="2026-01-15")
```

Or run directly:

```
python backtester_engine.py
```

Results are saved to:
- logs/backtest_trades.csv - Trade log
- logs/backtest_equity.csv - Equity curve

### Live Trading

1. Set CURRENT_MODE = MODE_LIVE in config.py
2. Configure MT5 credentials:

```python
MT5_LOGIN = your_account_number
MT5_PASSWORD = "your_password"
MT5_SERVER = "Broker-Server"
```

3. Run:

```
python main.py
```

### Configuration Validation

```
python config.py
```

### Import Verification

```
python -c "import config; import utils; import data_provider; import ml_regime; import strategy_logic; import risk_manager; import execution_mt5; import backtester_engine; import news_filter; import learning_engine; import basket_manager; print('All imports successful')"
```

## Module Descriptions

### Core Modules

| Module | Description |
|--------|-------------|
| config.py | Centralized configuration parameters |
| main.py | Entry point for live trading |
| utils.py | Utility functions (pip conversion, logging, etc.) |

### Data and Indicators

| Module | Description |
|--------|-------------|
| data_provider.py | MT5 data fetching, CSV loading, technical indicators |
| fetch_history.py | Historical data download from MT5 |

### Trading Logic

| Module | Description |
|--------|-------------|
| strategy_logic.py | Core trading strategy (grid levels, entry signals, position management) |
| ml_regime.py | ML volatility prediction and regime classification |
| risk_manager.py | Position sizing, de-leverage, equity protection |
| basket_manager.py | Basket profit calculation and closing |

### Execution

| Module | Description |
|--------|-------------|
| execution_mt5.py | MT5 order execution bridge |
| backtester_engine.py | High-precision backtesting engine |

### Supporting Modules

| Module | Description |
|--------|-------------|
| news_filter.py | High-impact news event filtering |
| learning_engine.py | Continuous learning and model retraining |

## Risk Management

### Position Sizing

Lot size is calculated based on risk percentage and stop loss:

```
Lot_Size = (Balance * Risk%) / (SL_Pips * Pip_Value_Per_Lot)
```

Where Pip_Value_Per_Lot = Contract_Size * Point = 100 * 0.01 = 1.0 for XAUUSD.

### De-leverage Logic

Risk automatically reduces when account grows:

1. Normal: 0.5% risk
2. When Balance >= 1.5x Initial: 0.3% risk
3. When Balance >= 1.8x Initial: Profit lock mode (0.3% risk, 40% peak drawdown stop)

### Equity Protection

- Global stop: Trading halts if equity drops 20% from initial balance
- Profit lock stop: Trading halts if equity drops 40% from peak (after profit lock)

## Troubleshooting

### Common Issues

1. MT5 connection failed
   - Verify MT5 terminal is running
   - Check credentials in config.py
   - Ensure terminal allows algo trading

2. No data loaded
   - Verify CSV file exists in data/ directory
   - Check date format (YYYY-MM-DD HH:MM:SS)
   - Ensure columns: timestamp, open, high, low, close, volume

3. ML training failed
   - Need minimum 10,000 samples for training
   - Check for NaN values in data
   - Verify indicator calculations succeed

4. Orders not placing
   - Check position limits (MAX_CONCURRENT_POSITIONS)
   - Verify margin requirements
   - Check if grid is paused (STRONG_TREND or PENDING_BREAKOUT regime)

### Log Files

- logs/gold_grid_bot.log - Main application log
- logs/performance_tracking.jsonl - ML prediction tracking
- logs/trade_feedback.jsonl - Trade outcome feedback
- logs/retrain_history.jsonl - Model retraining history

## Directory Structure

```
GoldTrader2/
|-- README.md                    # This file
|-- STRATEGY_DOCUMENTATION.md    # Detailed trading logic
|-- requirements.txt             # Python dependencies
|
|-- config.py                    # Configuration
|-- main.py                      # Entry point
|-- utils.py                     # Utilities
|
|-- data_provider.py             # Data and indicators
|-- ml_regime.py                 # ML regime prediction
|-- strategy_logic.py            # Core trading logic
|-- risk_manager.py              # Risk management
|-- execution_mt5.py             # MT5 bridge
|-- backtester_engine.py         # Backtester
|-- news_filter.py               # News filter
|-- learning_engine.py           # Continuous learning
|-- basket_manager.py            # Basket management
|-- fetch_history.py             # Historical data fetch
|
|-- data/                        # Historical data
|-- models/                      # ML models
|-- logs/                        # Log files
```

## License

This software is provided for educational purposes only. Use at your own risk.
