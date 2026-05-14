# Gold Trader Bot

## Overview
Gold Trader Bot is a sophisticated, dual-strategy automated trading system developed in Python using the MetaTrader 5 (MT5) SDK. It is designed primarily for XAUUSD (Gold) but supports multi-symbol trading. The system operates on a hybrid architecture that dynamically switches between a Trend Following strategy on the M5 timeframe and a Grid Trading strategy on the M1 timeframe based on market volatility and session times.

The system includes advanced risk management features tailored for capital preservation, including specific protections for Cent accounts, equity stop-loss mechanisms, and session-based blackout periods.

## System Architecture

The core of the system is the "Dual-Bot" engine which evaluates market conditions in real-time to determine the optimal trading mode:

1.  **Attack Mode (M5 Trend Following):** Active during high volatility and strong trend conditions (London/New York sessions).
2.  **Defense Mode (M1 Grid Trading):** Active during low volatility, sideway markets (Asian session), or when the trend is exhausted.

### Logic Flowchart

```text
+-----------------------------------------------------------------------+
|                        MAIN EXECUTION LOOP                            |
+-----------------------------------------------------------------------+
|                                                                       |
|  [START] --> [Connect to MT5]                                         |
|     |                                                                 |
|     v                                                                 |
|  [Time Check] ------------------------> [Blackout Period?] --(YES)--> | Sleep & Wait
|     | (No)                                                            |
|     v                                                                 |
|  [Data Feeds] --> Fetch M5 Candle Data (EMA, RSI, ADX)                |
|     |                                                                 |
|     v                                                                 |
|  [Dual-Bot Logic] --> Analyze Market State                            |
|     |                 (ADX vs EMA, ADX Slope)                         |
|     |                                                                 |
|     +---< Is Defense Mode? >--------------------------------------+   |
|     |           (YES)                                             |   |
|     v                                                             |   |
|  [M1 Grid Strategy]                                [M5 Trend Strategy]|
|     |                                                             |   |
|     +--> [Session Check] (Asian Only)                             |   |
|     |                                                             |   |
|     +--> [Spread Check] (Safety Filter)                           |   |
|     |                                                             |   |
|     +--> [Equity Check] (Drawdown Monitor)                        |   |
|     |                                                             |   |
|     +--> [Grid Logic] --> Place/Update Pending Orders             |   |
|                                                                   |   |
|     (NO) ---------------------------------------------------------+   |
|                                                                   |   |
|  [M5 Trend Strategy]                                              |   |
|     |                                                             |   |
|     +--> [Trend Filter] (Price vs EMA 200)                        |   |
|     |                                                             |   |
|     +--> [Pattern Recognition] (Engulfing)                        |   |
|     |                                                             |   |
|     +--> [Momentum Filter] (RSI 40-60)                            |   |
|     |                                                             |   |
|     +--> [ADX Filter] (Trend Strength)                            |   |
|     |                                                             |   |
|     +--> [Execute Market Order]                                   |   |
|                                                                   |   |
+-----------------------------------------------------------------------+
```

## Trading Strategies

### 1. M5 Trend Following (Attack Mode)
This strategy aims to capture substantial moves during trending markets.

*   **Indicators:**
    *   **EMA 200:** Determines the long-term trend direction.
        *   Price > EMA 200: Uptrend (Only Buy).
        *   Price < EMA 200: Downtrend (Only Sell).
    *   **RSI (14):** Filters momentum. Trades are only taken when RSI is within a specific range (e.g., 40-60) to avoid overbought/oversold extremes during trend initialization.
    *   **ADX (14):** Measures trend strength. Trades require ADX > Threshold (default 25) or dynamic calculation.
    *   **Price Action:** Identifies entry triggers via Engulfing candle patterns.

*   **Risk Management:**
    *   Stop Loss (SL): High/Low of the signal candle.
    *   Take Profit (TP): Fixed Risk:Reward ratio (Default 1:2).

### 2. M1 Grid Trading (Defense Mode)
This strategy capitalizes on price oscillations during sideways markets, specifically optimized for the Asian session.

*   **Activation Conditions:**
    *   **Time:** Asian Session (06:00 - 14:00 GMT+7).
    *   **Volatility:** ADX < EMA(ADX) or Negative ADX Slope.
*   **Mechanism:**
    *   Places a grid of Buy Limit and Sell Limit orders around the current price.
    *   **Spacing:** Wide spacing (e.g., 60 pips) to accommodate market noise and high spreads on Cent accounts.
    *   **Safety:** Checks spread before placing orders.
*   **Protection:**
    *   **Equity Stop Loss:** Automatically closes all grid positions if account equity drops by a defined percentage (e.g., 30%).

## Key Features

### Intelligent Market Analysis
*   **Adaptive ADX:** The system calculates a dynamic ADX threshold using an Exponential Moving Average (EMA) of previous ADX values. This allows the bot to adapt to changing volatility regimes rather than relying on a static number.
*   **Slope Detection:** Monitors the slope of the ADX indicator to detect when a trend is strengthening (Attack) or exhausting (Defense).

### Risk Management & Account Protection
*   **Blackout Periods:** Prevents trading during bank rollover times (04:00 - 06:00 GMT+7) when spreads are typically highest.
*   **Spread Filter:** Prevents grid initialization if the spread exceeds a safe threshold (critical for Cent accounts).
*   **De-leveraging:** Automatically reduces position size if the account balance drops below defined thresholds.
*   **Compounding:** Optional feature to increase lot size proportionally with account balance growth.
*   **Cent Account Optimization:** Specific logic allows for wider stop losses and grid spacing to withstand the specific conditions of Cent accounts.

## Configuration

All settings are managed in `config.py`.

### General Settings
*   `SYMBOL`: Trading pair (default "XAUUSD").
*   `TIMEFRAME`: Main timeframe for trend analysis (default M5).
*   `RISK_USD`: Base risk per trade in USD.

### Dual-Bot & Session
*   `USE_DUAL_BOT`: Enable/Disable the hybrid strategy.
*   `ASIAN_SESSION_START` / `END`: Define the window for M1 Grid Trading.
*   `BLACKOUT_START` / `END`: Define the non-trading window.

### Grid Strategy (Cent Safe)
*   `GRID_SPACING_PIPS`: Distance between grid orders.
*   `GRID_LEVELS`: Number of levels above/below price.
*   `USE_EQUITY_STOP`: Global shutdown trigger based on drawdown.

## Installation and Usage

### Prerequisites
*   Python 3.8 or higher.
*   MetaTrader 5 Terminal installed and logged in.
*   Required Python packages: `MetaTrader5`, `pandas`, `pandas_ta`, `numpy`.

### Setup
1.  Clone the repository to your local machine.
2.  Install dependencies:
    ```bash
    pip install MetaTrader5 pandas pandas_ta numpy
    ```
3.  Configure your account credentials and trading parameters in `config.py`.
    *   **Important:** Ensure `MT5_LOGIN`, `MT5_PASSWORD`, and `MT5_SERVER` are correct.

### Running the Bot
To start the automated trading system:
```bash
python main.py
```
The bot will attempt to connect to the MT5 terminal and begin scanning for trading opportunities.

### Backtesting
To simulate the strategy performance using historical data:
```bash
python backtest.py
```
This will run a simulation based on the parameters in `config.py` (with override capability in `backtest.py`) and output performance statistics and a detailed trade log.

## Disclaimer
This software is for educational purposes only. Trading Forex and Commodities involves high risk and may not be suitable for all investors. The developers assume no liability for any financial losses incurred while using this software. Always test thoroughly on a demo account before live deployment.
