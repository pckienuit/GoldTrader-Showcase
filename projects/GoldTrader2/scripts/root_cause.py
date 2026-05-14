"""Root cause analysis: SL clamping -> lot inflation -> instant closes"""
import json, csv

# Read config values
# From config.py:
GRID_SL_ATR_MULT = 0.8
GRID_SL_MIN = 40
GRID_SL_MAX = 150

GRID_STEP_ATR_MULT = 0.4
GRID_STEP_MIN = 25
GRID_STEP_MAX = 120

GRID_TP_ATR_MULT = 1.0
GRID_TP_MIN = 50
GRID_TP_MAX = 200

BASE_RISK_PERCENT = 0.5
DELEVERAGE_RISK_PERCENT = 0.3
MIN_LOT_SIZE = 0.01
XAUUSD_POINT = 0.01
XAUUSD_CONTRACT_SIZE = 100
INITIAL_BALANCE = 10000.0
DELEVERAGE_MULT = 1.5  # 15000

# Session SL multipliers
SESSION_SL = {
    'ASIA': 0.8,      # 00-08 UTC
    'EUROPE': 1.2,    # 08-13 UTC
    'EU-US': 1.3,     # 13-17 UTC
    'US': 1.1,        # 17-22 UTC
}

print("=" * 70)
print("ROOT CAUSE ANALYSIS: SL CLAMPING -> LOT INFLATION -> LOSSES")
print("=" * 70)

# 1. ATR effect on parameters
print("\n--- 1. HOW ATR AFFECTS PARAMS (XAUUSD $5000+, ATR M1) ---")
atr_scenarios = [200, 400, 600, 800, 1000, 1300, 1500]
for atr in atr_scenarios:
    step_raw = atr * GRID_STEP_ATR_MULT
    step_clamp = max(GRID_STEP_MIN, min(step_raw, GRID_STEP_MAX))
    sl_raw = atr * GRID_SL_ATR_MULT
    sl_clamp = max(GRID_SL_MIN, min(sl_raw, GRID_SL_MAX))
    tp_raw = atr * GRID_TP_ATR_MULT
    tp_clamp = max(GRID_TP_MIN, min(tp_raw, GRID_TP_MAX))
    
    hit_step = "CLAMPED" if step_raw != step_clamp else ""
    hit_sl = "CLAMPED" if sl_raw != sl_clamp else ""
    hit_tp = "CLAMPED" if tp_raw != tp_clamp else ""
    
    print(f"  ATR={atr:>5} -> Step: {step_raw:>6.0f} -> {step_clamp:>6.0f} {hit_step:>7} | "
          f"SL: {sl_raw:>6.0f} -> {sl_clamp:>6.0f} {hit_sl:>7} | "
          f"TP: {tp_raw:>6.0f} -> {tp_clamp:>6.0f} {hit_tp:>7}")

# 2. SL clamping -> lot size explosion
print("\n--- 2. SL CLAMPING -> LOT SIZE EXPLOSION ---")
print("Formula: Lot = Balance * Risk% / (SL_pips * Contract * PipSize)")
print(f"Balance=$10000, Risk=0.5%, Contract=100, PipSize=0.01")
print(f"pip_value_per_lot = 100 * 0.01 = 1.0")
print()

balances = [10000, 10200, 10500]
for balance in balances:
    risk_pct = 0.5  # or 0.3 if deleveraged
    risk_amount = balance * (risk_pct / 100.0)
    pip_value = XAUUSD_CONTRACT_SIZE * XAUUSD_POINT  # = 1.0
    
    for sl_name, sl_pips in [("REAL SL (ATR*0.8=1040)", 1040), ("CLAMPED SL (150)", 150), ("Session ASIA (150*0.8=120)", 120)]:
        lot = risk_amount / (sl_pips * pip_value)
        lot_norm = round(lot / 0.01) * 0.01
        lot_norm = max(0.01, lot_norm)
        print(f"  Bal=${balance}, {sl_name}: lot = ${risk_amount:.0f} / ({sl_pips} * 1.0) = {lot:.4f} -> {lot_norm:.2f}")
    print()

# 3. What actually happened in March (high lot trades)
print("\n--- 3. MARCH LOT 0.09 DECODED ---")
print("If lot=0.09 and SL is 150 (clamped max):")
print(f"  risk_amount = 0.09 * 150 * 1.0 = ${0.09 * 150 * 1.0:.2f}")
print(f"  This means balance * risk_pct / 100 = ${0.09 * 150:.0f}")
print(f"  At 0.5% risk: balance = ${0.09 * 150 / 0.005:.0f}")
print(f"  At 0.3% risk: balance = ${0.09 * 150 / 0.003:.0f}")
print()
print("BUT if SL should be ~1000 pips (real ATR*0.8):")
print(f"  With real SL: lot = 50 / (1000 * 1.0) = {50/1000:.4f} -> 0.05")
print(f"  With clamped SL=150: lot = 50 / (150 * 1.0) = {50/150:.4f} -> 0.33!!")
print(f"  RATIO: Lot is {1000/150:.1f}x BIGGER due to SL clamping!")

# 4. What about ASIA session (0.8x multiplier on clamped SL)
print("\n--- 4. ASIA SESSION MAKES IT WORSE ---")
for atr in [800, 1000, 1300]:
    sl_raw = atr * GRID_SL_ATR_MULT
    sl_clamp = min(sl_raw, GRID_SL_MAX)  # max 150
    sl_asia = sl_clamp * 0.8  # ASIA session multiplier
    
    # Lot calc with balance $10200, 0.5% risk
    risk = 10200 * 0.005
    lot_real = risk / (sl_raw * 1.0)
    lot_clamp = risk / (sl_clamp * 1.0)
    lot_asia = risk / (sl_asia * 1.0)
    
    lot_real_n = max(0.01, round(lot_real / 0.01) * 0.01)
    lot_clamp_n = max(0.01, round(lot_clamp / 0.01) * 0.01)
    lot_asia_n = max(0.01, round(lot_asia / 0.01) * 0.01)
    
    print(f"  ATR={atr}: Real SL={sl_raw:.0f} -> lot={lot_real_n:.2f} | "
          f"Clamped SL={sl_clamp:.0f} -> lot={lot_clamp_n:.2f} | "
          f"Asia SL={sl_asia:.0f} -> lot={lot_asia_n:.2f}")

# 5. Check actual SL from trade data
print("\n--- 5. ACTUAL SL FROM TRADE DATA (csv) ---")
trades = []
with open('logs/live_trade_history.csv') as f:
    reader = csv.DictReader(f)
    for row in reader:
        trades.append(row)

# March grid trades
march_grid = [t for t in trades if t['timestamp'][:7] == '2026-03' and t.get('trade_type') == 'GRID']
print("March Grid trades SL analysis:")
for t in march_grid:
    entry = float(t['entry_price'])
    sl = float(t['sl']) if t['sl'] else 0
    tp = float(t['tp']) if t['tp'] else 0
    vol = float(t['volume'])
    profit = float(t['profit_usd'])
    
    if sl > 0:
        if 'BUY' in t['type']:
            sl_pips = (entry - sl) / XAUUSD_POINT
        else:
            sl_pips = (sl - entry) / XAUUSD_POINT
    else:
        sl_pips = 0
    
    if tp > 0:
        if 'BUY' in t['type']:
            tp_pips = (tp - entry) / XAUUSD_POINT
        else:
            tp_pips = (entry - tp) / XAUUSD_POINT
    else:
        tp_pips = 0
    
    hold = float(t.get('hold_time_minutes', 0))
    print(f"  {t['timestamp'][:16]} {t['type']:>4} vol={vol:.2f} SL={sl_pips:>7.1f}p TP={tp_pips:>7.1f}p "
          f"hold={hold:.1f}m {t['outcome']:>9} ${profit:>+7.2f} | session={t.get('session','?')}")

# 6. TF instant close analysis
print("\n--- 6. TF INSTANT CLOSES DECODED ---")
tf_instant = [t for t in trades if t.get('trade_type') == 'TREND_FOLLOW' and float(t.get('hold_time_minutes', 99)) < 0.1]
print(f"Total TF instant closes: {len(tf_instant)}")
for t in tf_instant[-15:]:
    entry = float(t['entry_price'])
    exit_p = float(t['exit_price'])
    sl = float(t['sl']) if t['sl'] else 0
    vol = float(t['volume'])
    
    if sl > 0:
        if 'BUY' in t['type']:
            sl_dist = (entry - sl) / XAUUSD_POINT
            exit_dist = (exit_p - entry) / XAUUSD_POINT
        else:
            sl_dist = (sl - entry) / XAUUSD_POINT
            exit_dist = (entry - exit_p) / XAUUSD_POINT
    else:
        sl_dist = 0
        exit_dist = 0
    
    profit = float(t['profit_usd'])
    mae = float(t.get('mae_pips', 0) or 0)
    mfe = float(t.get('mfe_pips', 0) or 0)
    print(f"  {t['timestamp'][:16]} {t['type']:>4} vol={vol:.2f} SL_dist={sl_dist:>7.1f}p "
          f"exit_dist={exit_dist:>+7.1f}p MAE={mae:.0f} MFE={mfe:.0f} ${profit:>+6.2f}")
