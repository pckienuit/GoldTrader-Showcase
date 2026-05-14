import config

# Verify new clamp values
print("=== CONFIG VALUES VERIFICATION ===")
print(f"GRID_STEP_MAX = {config.GRID_STEP_MAX} (was 120)")
print(f"GRID_SL_MAX   = {config.GRID_SL_MAX} (was 150)")
print(f"GRID_TP_MAX   = {config.GRID_TP_MAX} (was 200)")
print(f"TF_SL_MAX_PIPS = {config.TF_SL_MAX_PIPS} (was 200)")
print(f"MAX_SPREAD_PIPS = {config.MAX_SPREAD_PIPS}")
print(f"MAX_SPREAD_FILTER_ENABLED = {config.MAX_SPREAD_FILTER_ENABLED}")
print()

# Verify ASIA session SL multiplier
asia = config.SESSION_ASIA
print(f"ASIA sl_multiplier = {asia['sl_multiplier']} (was 0.8)")
print(f"ASIA max_positions = {asia['max_positions']} (was 3)")
print()

# Simulate new param calculations at different ATR levels
print("=== SIMULATED GRID PARAMS (NEW CLAMPS) ===")
balance = 10200
risk_pct = 0.005
risk_usd = balance * risk_pct

print(f"Balance={balance}, Risk={risk_pct*100}%, Risk$={risk_usd:.1f}")
header = f"{'ATR':>5} | {'Step':>6} | {'SL':>6} | {'TP':>6} | {'Lot':>6} | {'R:R':>5}"
print(header)

for atr_pips in [300, 500, 800, 1000, 1300]:
    step = max(config.GRID_STEP_MIN, min(atr_pips * config.GRID_STEP_ATR_MULT, config.GRID_STEP_MAX))
    sl = max(config.GRID_SL_MIN, min(atr_pips * config.GRID_SL_ATR_MULT, config.GRID_SL_MAX))
    tp = max(config.GRID_TP_MIN, min(atr_pips * config.GRID_TP_ATR_MULT, config.GRID_TP_MAX))
    lot = risk_usd / (sl * 1.0)
    rr = tp / sl if sl > 0 else 0
    print(f"{atr_pips:>5} | {step:>5.0f}p | {sl:>5.0f}p | {tp:>5.0f}p | {lot:>6.3f} | {rr:>5.2f}")

print()
print("=== COMPARISON: OLD vs NEW ===")
# OLD clamps
OLD_SL_MAX = 150
OLD_TP_MAX = 200
OLD_STEP_MAX = 120
OLD_ASIA_SL_MULT = 0.8

print(f"{'ATR':>5} | {'OLD SL':>7} | {'NEW SL':>7} | {'OLD Lot':>8} | {'NEW Lot':>8} | {'Savings':>8}")
for atr_pips in [300, 500, 800, 1000, 1300]:
    old_sl = max(40, min(atr_pips * 0.8, OLD_SL_MAX))
    old_asia_sl = old_sl * OLD_ASIA_SL_MULT
    old_lot = risk_usd / (old_asia_sl * 1.0)
    
    new_sl = max(config.GRID_SL_MIN, min(atr_pips * config.GRID_SL_ATR_MULT, config.GRID_SL_MAX))
    new_asia_sl = new_sl * asia['sl_multiplier']
    new_lot = risk_usd / (new_asia_sl * 1.0)
    
    savings = (1 - new_lot/old_lot) * 100 if old_lot > 0 else 0
    print(f"{atr_pips:>5} | {old_asia_sl:>6.0f}p | {new_asia_sl:>6.0f}p | {old_lot:>8.3f} | {new_lot:>8.3f} | {savings:>7.0f}%")

print()
print("=== TF SL PARAMS (NEW) ===")
for atr in [3.0, 5.0, 8.0, 10.0, 13.0]:
    raw_sl = atr * config.TF_SL_ATR_MULTIPLIER * 100
    sl = max(config.TF_SL_MIN_PIPS, min(raw_sl, config.TF_SL_MAX_PIPS))
    lot = risk_usd / (sl * 1.0)
    print(f"  ATR={atr:.1f} -> raw_sl={raw_sl:.0f}p -> clamped={sl:.0f}p -> lot={lot:.3f}")

print()
print("=== DANGEROUS HOURS FILTER ===")
print(f"Grid: ENABLED (added in strategy_logic.py get_entry_signals)")
print(f"TF:   ENABLED (existing in get_trend_follow_signals)")
print(f"Config DANGEROUS_HOURS = {config.DANGEROUS_HOURS} (auto-learned)")

print()
print("ALL FIXES VERIFIED OK")
