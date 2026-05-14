import csv

trades = []
with open('logs/live_trade_history.csv') as f:
    for row in csv.DictReader(f):
        trades.append(row)

# Grid in March
march_grid = [t for t in trades if t['timestamp'][:7]=='2026-03' and t.get('trade_type')=='GRID']
print("=== MARCH GRID - SL/TP Hit Analysis ===")
for t in march_grid:
    sl = float(t['sl']) if t.get('sl') else 0
    tp = float(t['tp']) if t.get('tp') else 0
    exit_p = float(t['exit_price'])
    entry = float(t['entry_price'])
    sl_hit = abs(exit_p - sl) < 0.05 if sl > 0 else False
    tp_hit = abs(exit_p - tp) < 0.05 if tp > 0 else False
    hold = float(t.get('hold_time_minutes', 0))
    ts = t['timestamp'][:16]
    vol = t['volume']
    outcome = t['outcome']
    profit = float(t['profit_usd'])
    print(f"  {ts} vol={vol} SL_hit={str(sl_hit):>5} TP_hit={str(tp_hit):>5} hold={hold:.1f}m {outcome:>9} ${profit:+.2f}")

# TF in March - instant close pattern 
print()
print("=== MARCH TF - Instant Closes (< 0.1 min) ===")
march_tf = [t for t in trades if t['timestamp'][:7]=='2026-03' and t.get('trade_type')=='TREND_FOLLOW']
march_tf_instant = [t for t in march_tf if float(t.get('hold_time_minutes', 99)) < 0.1]
sl_hits = sum(1 for t in march_tf_instant if t.get('sl') and abs(float(t['exit_price']) - float(t['sl'])) < 0.05)
print(f"  Total instant: {len(march_tf_instant)}, of March TF: {len(march_tf)}")

for t in march_tf_instant:
    sl = float(t['sl']) if t.get('sl') else 0
    tp = float(t['tp']) if t.get('tp') else 0
    exit_p = float(t['exit_price'])
    entry = float(t['entry_price'])
    sl_hit = abs(exit_p - sl) < 0.05 if sl > 0 else False
    tp_hit = abs(exit_p - tp) < 0.05 if tp > 0 else False
    hold = float(t.get('hold_time_minutes', 0))
    sl_dist = abs(entry - sl) * 100 if sl > 0 else 0  # in pips
    exit_dist = abs(entry - exit_p) * 100  # in pips 
    ts = t['timestamp'][:16]
    ttype = t['type']
    vol = t['volume']
    outcome = t['outcome']
    profit = float(t['profit_usd'])
    print(f"  {ts} {ttype:>4} vol={vol} SL_dist={sl_dist:.0f}p exit_dist={exit_dist:.0f}p SL_hit={str(sl_hit):>5} {outcome:>9} ${profit:+.2f}")

# Summary of ALL instant close problems
print()
print("=== ALL MONTHS - Instant Close Pattern ===")
for month in ['2026-02', '2026-03']:
    tf = [t for t in trades if t['timestamp'][:7]==month and t.get('trade_type')=='TREND_FOLLOW']
    tf_inst = [t for t in tf if float(t.get('hold_time_minutes', 99)) < 0.1]
    inst_loss = sum(float(t['profit_usd']) for t in tf_inst if t['outcome'] == 'LOSS')
    inst_win = sum(float(t['profit_usd']) for t in tf_inst if t['outcome'] == 'WIN')
    inst_be = sum(1 for t in tf_inst if t['outcome'] == 'BREAKEVEN')
    print(f"  {month}: TF total={len(tf)} instant={len(tf_inst)} ({len(tf_inst)*100/max(len(tf),1):.0f}%) BE={inst_be} loss=${inst_loss:.2f} win=${inst_win:.2f}")

# Check: is SL_dist getting tighter in March?
print()
print("=== SL DISTANCE COMPARISON (pips) ===")
for month in ['2026-02', '2026-03']:
    tf = [t for t in trades if t['timestamp'][:7]==month and t.get('trade_type')=='TREND_FOLLOW']
    sl_dists = []
    for t in tf:
        sl = float(t['sl']) if t.get('sl') else 0
        entry = float(t['entry_price'])
        if sl > 0:
            sl_dists.append(abs(entry - sl) * 100)
    if sl_dists:
        sl_dists.sort()
        avg = sum(sl_dists) / len(sl_dists)
        p10 = sl_dists[len(sl_dists)//10]
        p50 = sl_dists[len(sl_dists)//2]
        p90 = sl_dists[int(len(sl_dists)*0.9)]
        print(f"  {month}: avg={avg:.0f} p10={p10:.0f} p50={p50:.0f} p90={p90:.0f} min={sl_dists[0]:.0f} max={sl_dists[-1]:.0f}")

# Check Grid SL distance
print()
print("=== GRID SL DISTANCE (pips, both months) ===")
for month in ['2026-02', '2026-03']:
    grid = [t for t in trades if t['timestamp'][:7]==month and t.get('trade_type')=='GRID']
    sl_dists = []
    for t in grid:
        sl = float(t['sl']) if t.get('sl') else 0
        entry = float(t['entry_price'])
        if sl > 0:
            sl_dists.append(abs(entry - sl) * 100)
    if sl_dists:
        avg = sum(sl_dists) / len(sl_dists)
        print(f"  {month}: avg={avg:.0f} min={min(sl_dists):.0f} max={max(sl_dists):.0f} count={len(sl_dists)}")
    else:
        print(f"  {month}: no Grid trades with SL")

# Final: the key calculation chain
print()
print("=== MATHEMATICAL PROOF: SL CLAMPING -> LOT INFLATION ===")
balance = 10200  # approx March balance
risk_pct = 0.005
risk_usd = balance * risk_pct
atr_values = [300, 500, 800, 1000, 1300]
SL_MAX = 150
SL_MULT = 0.8  # ATR multiplier for SL

print(f"  Balance=${balance}, Risk={risk_pct*100}%, Risk$={risk_usd:.1f}")
print(f"  pip_value_per_lot = contract_size(100) * pip_size(0.01) = 1.0")
print(f"  Lot = Risk$ / (SL_pips * pip_value_per_lot)")
print()
print(f"  {'ATR':>5} | {'Real SL':>8} | {'Clamped SL':>10} | {'ASIA SL':>8} | {'Real Lot':>8} | {'Clamp Lot':>9} | {'ASIA Lot':>8} | {'Inflation':>9}")
for atr in atr_values:
    real_sl = atr * SL_MULT
    clamped = min(real_sl, SL_MAX)
    asia_sl = clamped * 0.8
    real_lot = risk_usd / (real_sl * 1.0)
    clamp_lot = risk_usd / (clamped * 1.0) 
    asia_lot = risk_usd / (asia_sl * 1.0)
    inflation = asia_lot / real_lot
    print(f"  {atr:>5} | {real_sl:>7.0f}p | {clamped:>9.0f}p | {asia_sl:>7.0f}p | {real_lot:>8.3f} | {clamp_lot:>9.3f} | {asia_lot:>8.3f} | {inflation:>8.1f}x")
