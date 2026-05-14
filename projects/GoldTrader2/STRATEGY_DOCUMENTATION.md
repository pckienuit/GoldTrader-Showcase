# Strategy Documentation

Comprehensive technical documentation for the Adaptive M1 Gold Grid Bot trading logic, including all entry/exit conditions, regime classification, and adaptive filter systems.

## Table of Contents

1. [Grid Trading Fundamentals](#grid-trading-fundamentals)
2. [Technical Indicators](#technical-indicators)
3. [Regime Classification System](#regime-classification-system)
4. [Adaptive Entry Filters](#adaptive-entry-filters)
5. [Entry Conditions](#entry-conditions)
6. [Exit Conditions](#exit-conditions)
7. [Position Management](#position-management)
8. [Risk Calculations](#risk-calculations)
9. [Session-Based Adjustments](#session-based-adjustments)
10. [ML Integration](#ml-integration)

---

## Grid Trading Fundamentals

### Grid Structure

The grid places pending orders above and below the current price:

```
SELL_LIMIT levels: price + step, price + 2*step, price + 3*step, ...
BUY_LIMIT levels:  price - step, price - 2*step, price - 3*step, ...
```

### Grid Step Calculation

Base grid step is dynamically adjusted by:

1. ML-predicted volatility (ATR)
2. Session multipliers
3. Smart Gap (Z-Score based expansion)

**Formula:**

```
Final_Grid_Step = Base_Step * Session_Multiplier * Smart_Gap_Multiplier
```

**Smart Gap Formula:**

When |Z-Score| > 1.0, grid expands to avoid catching falling knives:

```
Smart_Gap_Multiplier = 1.0 + (|Z| * 0.3)
Smart_Gap_Multiplier = min(Smart_Gap_Multiplier, 2.0)
```

Example:
- Z = 0: multiplier = 1.0
- Z = 2: multiplier = 1.6
- Z = 3: multiplier = 1.9 (capped at 2.0)

### Grid Bounds

Grid step is clamped to prevent extreme values:

```
Grid_Step = max(MIN_GRID_STEP_PIPS, min(calculated_step, MAX_GRID_STEP_PIPS))
Grid_Step in [10, 80] pips
```

---

## Technical Indicators

### Average True Range (ATR)

Measures volatility using the true range of price movement.

**True Range:**

```
TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)
```

**ATR Calculation:**

```
ATR_N = (1/N) * sum(TR) over N periods
```

Periods used: ATR_14 (short-term), ATR_50 (long-term)

### Relative Strength Index (RSI)

Momentum oscillator measuring speed and magnitude of price changes.

**Formula:**

```
RSI = 100 - (100 / (1 + RS))
RS = Average_Gain / Average_Loss
```

Period: 14

Thresholds:
- Oversold: RSI < 50 (relaxed for grid trading)
- Overbought: RSI > 50 (relaxed for grid trading)
- Extreme oversold: RSI < 30
- Extreme overbought: RSI > 70

### Exponential Moving Average (EMA)

Trend indicator with more weight on recent prices.

**Formula:**

```
EMA_t = alpha * Price_t + (1 - alpha) * EMA_{t-1}
alpha = 2 / (period + 1)
```

Period: EMA_200 (long-term trend)

### Average Directional Index (ADX)

Measures trend strength (not direction).

**Directional Movement:**

```
+DM = H_t - H_{t-1}  (if positive and > -DM)
-DM = L_{t-1} - L_t  (if positive and > +DM)
```

**Directional Indicators:**

```
+DI = 100 * (+DM_smoothed / ATR)
-DI = 100 * (-DM_smoothed / ATR)
```

**ADX Calculation:**

```
DX = 100 * |+DI - -DI| / (+DI + -DI)
ADX = SMA(DX, period)
```

Period: 14

### Hurst Exponent

Determines if market is mean-reverting or trending.

```
H < 0.45: Mean-reverting (anti-persistent) - GOOD for grid
H = 0.50: Random walk (Brownian motion)
H > 0.55: Trending (persistent) - DANGEROUS for grid
```

Calculated using variance of lagged differences method over 50-period window.

### Bollinger Bands

Volatility bands for squeeze detection.

```
BB_Middle = SMA(close, 20)
BB_Upper = BB_Middle + (2.0 * StdDev)
BB_Lower = BB_Middle - (2.0 * StdDev)
BB_Width = (Upper - Lower) / Middle
```

**Squeeze Detection:**

```
BB_Squeeze = true if BB_Width < 20th percentile of last 100 widths
```

Squeeze indicates low volatility, potential breakout incoming.

### Z-Score

Measures how far price deviates from mean in standard deviations.

```
Z_Score = (Price - SMA) / StdDev
```

Period: 20

Interpretation:
- |Z| > 1.0: Price extended from mean
- |Z| > 1.5: Extreme deviation
- Z > 0: Price above mean (potential overbought)
- Z < 0: Price below mean (potential oversold)

### Stochastic Oscillator

Momentum indicator comparing close to high-low range.

```
%K = 100 * (Close - Low_N) / (High_N - Low_N)
%D = SMA(%K, 3)
```

Period: %K = 14, %D = 3

Thresholds:
- Oversold: %K < 20
- Overbought: %K > 80

---

## Regime Classification System

The system classifies market into 5 regimes, each with specific trading rules.

### Regime Definitions

| Regime | ADX Condition | Hurst Condition | DI Condition | Action |
|--------|---------------|-----------------|--------------|--------|
| SIDEWAYS | ADX < 20 | H < 0.45 | - | Normal grid trading |
| MILD_TREND | 20 <= ADX < 25 | - | - | Grid with caution |
| TRENDING | 25 <= ADX < 40 | H > 0.55 | |DI+ - DI-| > 10 | Trend-following only |
| STRONG_TREND | ADX >= 40 | H > 0.55 | - | PAUSE grid |
| PENDING_BREAKOUT | Any | Any | - | PAUSE grid (BB squeeze) |

### Classification Logic

```python
def classify_regime(adx, hurst, bb_squeeze, plus_di, minus_di):
    
    # Priority 1: Bollinger Squeeze
    if bb_squeeze:
        return 'PENDING_BREAKOUT'
    
    # Priority 2: Strong Trend
    if adx >= 40 and hurst >= 0.55:
        return 'STRONG_TREND'
    
    # Priority 3: Trending
    if adx >= 25 and abs(plus_di - minus_di) > 10 and hurst >= 0.55:
        return 'TRENDING'
    
    # Priority 4: Mild Trend
    if adx >= 20:
        return 'MILD_TREND'
    
    # Default: Sideways
    return 'SIDEWAYS'
```

### Regime-Specific Parameters

| Regime | Grid Multiplier | TP Multiplier | Max Positions | Counter-Trend Allowed |
|--------|-----------------|---------------|---------------|----------------------|
| SIDEWAYS | 1.0 | 1.3 | 2 | Yes |
| MILD_TREND | 1.3 | 1.1 | 1 | Yes |
| TRENDING | 1.5 | 0.9 | 1 | No |
| STRONG_TREND | - | - | 0 | Grid paused |
| PENDING_BREAKOUT | - | - | 0 | Grid paused |

---

## Adaptive Entry Filters

Filters are automatically enabled/disabled based on detected regime.

### Filter Configuration by Regime

| Regime | RSI Filter | Z-Score Filter | MTF Filter | MTF Strict Mode |
|--------|------------|----------------|------------|-----------------|
| SIDEWAYS | Enabled | Enabled | Disabled | - |
| MILD_TREND | Disabled | Enabled | Disabled | - |
| TRENDING | Disabled | Disabled | Enabled | Yes (strict) |
| STRONG_TREND | - | - | - | Grid paused |
| PENDING_BREAKOUT | - | - | - | Grid paused |

### RSI Filter

Active only in SIDEWAYS and MILD_TREND regimes.

**BUY_LIMIT allowed when:**
```
RSI < RSI_OVERSOLD (default: 50)
```

**SELL_LIMIT allowed when:**
```
RSI > RSI_OVERBOUGHT (default: 50)
```

Note: Thresholds are relaxed (50) for grid trading to allow more entries.

### Z-Score Filter

Active in SIDEWAYS and MILD_TREND regimes.

**BUY_LIMIT allowed when:**
```
Z-Score < -ZSCORE_ENTRY_MIN (default: -0.5)
```

**SELL_LIMIT allowed when:**
```
Z-Score > ZSCORE_ENTRY_MIN (default: 0.5)
```

### MTF Confluence Filter

Active only in TRENDING regime with strict mode.

Uses M15 EMA_50 for trend direction (faster response than H1):

```
MTF_Trend = 'BULLISH' if M15_Close > M15_EMA_50 else 'BEARISH'
```

**Strict Mode Rules:**
- BUY blocked when price is below M15 EMA_50
- SELL blocked when price is above M15 EMA_50

---

## Entry Conditions

### Pre-Entry Checks

Before generating any entry signal, the system checks:

1. **Grid Pause Check:**
   ```
   if regime in ['STRONG_TREND', 'PENDING_BREAKOUT']:
       return []  # No entries
   ```

2. **Position Limit Check:**
   ```
   if open_positions >= max_positions_for_regime:
       return []  # No entries
   ```

3. **Pending Order Limit Check:**
   ```
   if pending_orders >= MAX_PENDING_ORDERS:
       return []  # No entries
   ```

### BUY_LIMIT Entry Conditions

A BUY_LIMIT order is generated when ALL conditions are met:

1. **Grid Level Valid:**
   ```
   buy_level < current_price
   distance = |current_price - buy_level| <= max_order_distance
   max_order_distance = current_grid_step * 5 (in pips)
   ```

2. **No Duplicate Order:**
   ```
   no existing pending order within 5 pips of buy_level
   ```

3. **Trend-Following Check (TRENDING regime only):**
   ```
   if regime == 'TRENDING' and trend_direction == 'BEARISH':
       skip BUY signal
   ```

4. **MTF Filter (if enabled):**
   ```
   if mtf_filter_enabled and price < H1_EMA_200:
       skip BUY signal (in strict mode)
   ```

5. **RSI Filter (if enabled in SIDEWAYS/MILD_TREND):**
   ```
   if rsi_filter_enabled and RSI >= RSI_OVERSOLD:
       skip BUY signal
   ```

6. **Z-Score Filter (if enabled in SIDEWAYS/MILD_TREND):**
   ```
   if zscore_filter_enabled and Z_Score > -ZSCORE_ENTRY_MIN:
       skip BUY signal
   ```

### SELL_LIMIT Entry Conditions

A SELL_LIMIT order is generated when ALL conditions are met:

1. **Grid Level Valid:**
   ```
   sell_level > current_price
   distance = |sell_level - current_price| <= max_order_distance
   ```

2. **No Duplicate Order:**
   ```
   no existing pending order within 5 pips of sell_level
   ```

3. **Trend-Following Check (TRENDING regime only):**
   ```
   if regime == 'TRENDING' and trend_direction == 'BULLISH':
       skip SELL signal
   ```

4. **MTF Filter (if enabled):**
   ```
   if mtf_filter_enabled and price > H1_EMA_200:
       skip SELL signal (in strict mode)
   ```

5. **RSI Filter (if enabled in SIDEWAYS/MILD_TREND):**
   ```
   if rsi_filter_enabled and RSI <= RSI_OVERBOUGHT:
       skip SELL signal
   ```

6. **Z-Score Filter (if enabled in SIDEWAYS/MILD_TREND):**
   ```
   if zscore_filter_enabled and Z_Score < ZSCORE_ENTRY_MIN:
       skip SELL signal
   ```

### Order Parameters

For each valid entry signal:

```
BUY_LIMIT:
  price: buy_level
  SL: buy_level - 50 pips (fixed)
  TP: buy_level + current_tp (dynamic, 80 * multiplier)
  volume: calculated from risk manager

SELL_LIMIT:
  price: sell_level
  SL: sell_level + 50 pips (fixed)
  TP: sell_level - current_tp (dynamic)
  volume: calculated from risk manager
```

---

## Exit Conditions

### Take Profit (TP)

Each position has individual TP set at entry:

```
BUY TP: entry_price + TP_pips
SELL TP: entry_price - TP_pips
```

TP is regime-adjusted:
- SIDEWAYS: TP = BASE_TP * 1.3 = 104 pips
- MILD_TREND: TP = BASE_TP * 1.1 = 88 pips
- TRENDING: TP = BASE_TP * 0.9 = 72 pips

### Stop Loss (SL)

Fixed at entry, then managed:

```
Initial SL: 50 pips from entry
Breakeven: Moved to entry + 5 pips after +10 pips profit
Trailing: Trails at 8 pips from price after +15 pips profit
```

### Breakeven Logic

Triggers when position reaches BREAKEVEN_TRIGGER_PIPS (10 pips) profit:

```python
# BUY position
if (current_price - entry_price) >= 10 pips:
    new_SL = entry_price + 5 pips  # Lock 5 pips profit
    if new_SL > current_SL:
        update SL

# SELL position
if (entry_price - current_price) >= 10 pips:
    new_SL = entry_price - 5 pips  # Lock 5 pips profit
    if new_SL < current_SL:
        update SL
```

### Trailing Stop Logic

Activates after TRAILING_STOP_ACTIVATION_PIPS (15 pips) profit:

```python
# BUY position
if profit >= 15 pips:
    trailing_SL = current_price - 8 pips
    if trailing_SL > current_SL:
        update SL to trailing_SL

# SELL position
if profit >= 15 pips:
    trailing_SL = current_price + 8 pips
    if trailing_SL < current_SL:
        update SL to trailing_SL
```

Trailing updates every M1 candle for maximum responsiveness.

### Basket Close

When multiple positions accumulate profit, close all at once:

```
Trigger conditions (OR):
  - Total basket profit >= 50 pips
  - Total basket profit >= 0.5% of account

Minimum positions required: 2
```

### Equity Stop

Emergency exit when equity drops too far:

```
Global Stop: equity < initial_balance * (1 - 20%)
Profit Lock Stop: equity < peak_balance * (1 - 40%)  # After profit lock
```

---

## Position Management

### Stale Order Cleanup

Pending orders are cancelled when:

```
Order age > 1 hour
OR
Order distance from current price > 100 pips
```

### Position State Tracking

Each position tracks:

```python
{
    'type': 'BUY' or 'SELL',
    'price': entry_price,
    'volume': lot_size,
    'sl': current_stop_loss,
    'tp': take_profit,
    'ticket': MT5_ticket_number,
    'timestamp': entry_time,
    'breakeven_set': True/False
}
```

---

## Risk Calculations

### Lot Size Formula

```
Risk_Amount = Balance * (Risk_Percent / 100)
Pip_Value_Per_Lot = Contract_Size * Point = 100 * 0.01 = 1.0
Lot_Size = Risk_Amount / (SL_Pips * Pip_Value_Per_Lot)
```

Example:
- Balance: $10,000
- Risk: 0.5%
- SL: 50 pips
- Lot_Size = ($10,000 * 0.005) / (50 * 1.0) = $50 / 50 = 0.10 lots

### Risk Percentage Tiers

| Condition | Risk % |
|-----------|--------|
| Normal | 0.5% |
| Balance >= 1.5x Initial | 0.3% |
| Profit Locked (Balance >= 1.8x Initial) | 0.3% |
| High-Volatility Session | Risk * 0.7 |

### Minimum Lot Size

Always enforced at 0.01 lots regardless of calculation:

```
if calculated_lot < 0.01:
    lot_size = 0.01
```

---

## Session-Based Adjustments

Grid and TP multipliers vary by trading session (all times UTC):

### ASIA Session (00:00 - 08:00)

Low volatility, range-bound conditions:
- Grid Step Multiplier: 0.8 (tighter grid)
- TP Multiplier: 0.7 (shorter targets)
- Max Positions: 3 (more positions allowed)

### EUROPE Session (08:00 - 13:00)

Medium volatility, balanced:
- Grid Step Multiplier: 1.0
- TP Multiplier: 1.0
- Max Positions: 2

### EU-US OVERLAP Session (13:00 - 17:00)

Highest volatility, most dangerous:
- Grid Step Multiplier: 1.5 (widest grid)
- TP Multiplier: 1.3 (longest targets)
- Max Positions: 1 (single position only)

### US Session (17:00 - 22:00)

Medium-high volatility:
- Grid Step Multiplier: 1.2
- TP Multiplier: 1.1
- Max Positions: 2

### NIGHT Session (22:00 - 00:00)

Low volatility, preparation for Asia:
- Grid Step Multiplier: 0.9
- TP Multiplier: 0.8
- Max Positions: 2

### Final Parameter Calculation

```
final_grid_step = base_grid_step * session_multiplier * regime_multiplier * smart_gap_multiplier
final_tp = base_tp * session_tp_multiplier * regime_tp_multiplier
final_max_positions = min(session_max_positions, regime_max_positions)
```

---

## ML Integration

### Feature Engineering

9 features are calculated for ML prediction:

| Feature | Formula | Purpose |
|---------|---------|---------|
| atr_ratio | ATR_14 / ATR_50 | Short vs long volatility |
| rsi_momentum | RSI_14 | Market momentum |
| price_vs_ema | (Close - EMA_200) / ATR_14 | Trend position |
| range_ratio | (H_4h - L_4h) / (ATR_14 * 240) | Normalized range |
| volume_ratio | Volume / SMA(Volume, 20) | Volume anomaly |
| hour_sin | sin(2 * pi * hour / 24) | Time of day |
| hour_cos | cos(2 * pi * hour / 24) | Time of day |
| dow_sin | sin(2 * pi * day_of_week / 5) | Day of week |
| dow_cos | cos(2 * pi * day_of_week / 5) | Day of week |

### Volatility Prediction

Random Forest or XGBoost model predicts ATR for next 2 hours (120 M1 candles).

```
Input: 9 scaled features
Output: Predicted ATR value
Training: Minimum 10,000 samples, retrain every 3 days
```

### Dynamic Grid Step from ML

```
predicted_atr = ML_model.predict(features)
grid_step_pips = predicted_atr * 100 * regime_multiplier
grid_step_pips = clamp(grid_step_pips, 10, 80)
```

### Model Persistence

Models are saved to:
- models/ml_regime_model.pkl - Trained model
- models/ml_scaler.pkl - Feature scaler
- models/versions/ - Model backups

### Auto-Retraining

Conditions for retraining:
- Time-based: Every 3 days
- Performance-based: Prediction accuracy < 55%

Process:
1. Backup current model
2. Fetch latest 30,000 M1 candles
3. Train new model
4. Evaluate performance
5. Rollback if new model is worse

---

## News Filter

### High-Impact Events

Trading pauses around these USD events:

```
NFP, Non-Farm Payrolls
FOMC, Federal Reserve decisions
Interest Rate announcements
GDP releases
CPI, Inflation reports
Unemployment data
Retail Sales
```

### Time Buffers

```
Before news: 30 minutes (no new entries)
After news: 15 minutes (resume trading)
```

### News Calendar

Fetched from: https://nfs.faireconomy.media/ff_calendar_thisweek.json

Refresh interval: Every 6 hours

---

## Summary of Key Thresholds

| Parameter | Value | Purpose |
|-----------|-------|---------|
| ADX < 20 | SIDEWAYS regime | Best for grid |
| ADX 20-25 | MILD_TREND regime | Careful grid |
| ADX 25-40 | TRENDING regime | Trend only |
| ADX > 40 | STRONG_TREND | Pause grid |
| Hurst < 0.45 | Mean-reverting | Good for grid |
| Hurst > 0.55 | Trending | Bad for grid |
| BB Squeeze | Pending breakout | Pause grid |
| RSI < 50 | Oversold (relaxed) | BUY allowed |
| RSI > 50 | Overbought (relaxed) | SELL allowed |
| Z < -0.5 | Mean reversion BUY zone | BUY signal |
| Z > 0.5 | Mean reversion SELL zone | SELL signal |
| +10 pips profit | Breakeven trigger | Move SL to BE |
| +15 pips profit | Trailing activation | Start trailing |
| 8 pips | Trailing distance | Trail SL |
| 50 pips | Fixed initial SL | Risk control |
| 0.5% | Base risk | Position sizing |
| 20% | Equity stop | Emergency exit |
