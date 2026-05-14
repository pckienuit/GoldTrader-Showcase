"""Quick analysis of trade logs for clamping and behavioral issues"""
import json
from collections import defaultdict

# Parse trade_feedback
tf = []
with open('logs/trade_feedback.jsonl') as f:
    for line in f:
        if line.strip():
            tf.append(json.loads(line))

print(f"=== TRADE FEEDBACK ANALYSIS ({len(tf)} trades) ===")
print(f"Date range: {tf[0]['timestamp'][:10]} to {tf[-1]['timestamp'][:10]}")

# 1. TP Clamping analysis
tp_200 = sum(1 for t in tf if t['tp_used'] == 200.0)
tp_0 = sum(1 for t in tf if t['tp_used'] == 0)
print(f"\n--- TP CLAMPING ---")
print(f"TP=200 (max clamp): {tp_200}/{len(tf)} = {tp_200/len(tf)*100:.1f}%")
print(f"TP=0: {tp_0}")

# 2. Grid step distribution
steps = [t['grid_step_used'] for t in tf]
print(f"\n--- GRID STEP DISTRIBUTION ---")
print(f"Min: {min(steps):.1f}, Max: {max(steps):.1f}, Avg: {sum(steps)/len(steps):.1f}")
step_96 = sum(1 for s in steps if s == 96.0)
step_156 = sum(1 for s in steps if s == 156.0)
step_180 = sum(1 for s in steps if s == 180.0)
print(f"Step=96 (floor): {step_96}, Step=156: {step_156}, Step=180: {step_180}")
step_le120 = sum(1 for s in steps if s <= 120)
step_120_200 = sum(1 for s in steps if 120 < s <= 200)
step_gt200 = sum(1 for s in steps if s > 200)
print(f"Step<=120: {step_le120}, 120<Step<=200: {step_120_200}, Step>200: {step_gt200}")

# 3. Asymmetric R:R: grid_step > TP
asym = [t for t in tf if t['grid_step_used'] > t['tp_used'] and t['tp_used'] > 0]
print(f"\n--- ASYMMETRIC R:R (grid_step > TP 200) ---")
print(f"Trades with step > TP: {len(asym)}/{len(tf)} = {len(asym)/len(tf)*100:.1f}%")
if asym:
    aw = sum(1 for t in asym if t['outcome'] == 'WIN')
    al = sum(1 for t in asym if t['outcome'] == 'LOSS')
    ap = sum(t['profit_pips'] for t in asym)
    print(f"  Wins: {aw}, Losses: {al}, WR: {aw/(aw+al)*100:.1f}%, Pips: {ap:.0f}")

sym = [t for t in tf if t['grid_step_used'] <= t['tp_used'] and t['tp_used'] > 0]
if sym:
    sw = sum(1 for t in sym if t['outcome'] == 'WIN')
    sl = sum(1 for t in sym if t['outcome'] == 'LOSS')
    sp = sum(t['profit_pips'] for t in sym)
    print(f"\nTrades with step <= TP: {len(sym)}, Wins: {sw}, Losses: {sl}, WR: {sw/(sw+sl)*100:.1f}%, Pips: {sp:.0f}")

# 4. Profit by grid_step bucket
buckets = {'<100': [], '100-150': [], '150-200': [], '200-300': [], '300+': []}
for t in tf:
    s = t['grid_step_used']
    if s < 100: buckets['<100'].append(t)
    elif s <= 150: buckets['100-150'].append(t)
    elif s <= 200: buckets['150-200'].append(t)
    elif s <= 300: buckets['200-300'].append(t)
    else: buckets['300+'].append(t)

print(f"\n--- PROFIT BY GRID_STEP BUCKET ---")
for bk, trades in buckets.items():
    if not trades:
        continue
    wins = sum(1 for t in trades if t['outcome'] == 'WIN')
    losses = sum(1 for t in trades if t['outcome'] == 'LOSS')
    total_pips = sum(t['profit_pips'] for t in trades)
    wr = wins / (wins + losses) * 100 if wins + losses > 0 else 0
    print(f"  {bk:>8}: {len(trades):>3} trades, WR={wr:>5.1f}%, pips={total_pips:>+8.0f}")

# 5. Monthly performance
months = defaultdict(list)
for t in tf:
    m = t['timestamp'][:7]
    months[m].append(t)

print(f"\n--- MONTHLY PERFORMANCE ---")
for m in sorted(months.keys()):
    trades = months[m]
    w = sum(1 for t in trades if t['outcome'] == 'WIN')
    l = sum(1 for t in trades if t['outcome'] == 'LOSS')
    p = sum(t['profit_pips'] for t in trades)
    wr = w / (w + l) * 100 if w + l > 0 else 0
    print(f"  {m}: {len(trades):>3} trades, WR={wr:>5.1f}%, pips={p:>+8.0f}")

# 6. Dangerous hours
with open('logs/dangerous_hours.json') as f:
    dh = json.load(f)
dangerous = set(dh['dangerous_hours'])
print(f"\n--- DANGEROUS HOURS {sorted(dangerous)} ---")
dh_trades = [t for t in tf if int(t['timestamp'][11:13]) in dangerous]
print(f"Trades during dangerous hours: {len(dh_trades)}")
if dh_trades:
    dl = sum(1 for t in dh_trades if t['outcome'] == 'LOSS')
    dp = sum(t['profit_pips'] for t in dh_trades)
    print(f"  Losses: {dl}, Total pips: {dp:+.0f}")

# 7. Live trade history analysis
import csv
trades = []
with open('logs/live_trade_history.csv') as f:
    reader = csv.DictReader(f)
    for row in reader:
        trades.append(row)

print(f"\n=== LIVE TRADE HISTORY ({len(trades)} trades) ===")

# Grid vs TF breakdown
grid = [t for t in trades if t.get('trade_type') == 'GRID']
tf_trades = [t for t in trades if t.get('trade_type') == 'TREND_FOLLOW']
other = [t for t in trades if t.get('trade_type') not in ['GRID', 'TREND_FOLLOW']]

def analyze_group(name, group):
    if not group:
        return
    wins = sum(1 for t in group if t['outcome'] == 'WIN')
    losses = sum(1 for t in group if t['outcome'] == 'LOSS')
    be = sum(1 for t in group if t['outcome'] == 'BREAKEVEN')
    profit = sum(float(t['profit_usd']) for t in group)
    pips = sum(float(t['profit_pips']) for t in group)
    wr = wins / (wins + losses) * 100 if wins + losses > 0 else 0
    # Avg hold time
    holds = [float(t['hold_time_minutes']) for t in group if t.get('hold_time_minutes')]
    avg_hold = sum(holds) / len(holds) if holds else 0
    print(f"\n  {name}: {len(group)} trades")
    print(f"    W/L/BE: {wins}/{losses}/{be}, WR: {wr:.1f}%")
    print(f"    Profit: ${profit:+.2f}, Pips: {pips:+.0f}")
    print(f"    Avg hold: {avg_hold:.1f} min")

analyze_group("GRID", grid)
analyze_group("TREND_FOLLOW", tf_trades)
analyze_group("OTHER", other)

# 8. Lot size analysis
print(f"\n--- LOT SIZE ANALYSIS ---")
volumes = defaultdict(list)
for t in trades:
    v = float(t.get('volume', 0))
    tp = t.get('trade_type', 'UNKNOWN')
    volumes[tp].append(v)

for tp, vols in sorted(volumes.items()):
    print(f"  {tp}: min={min(vols):.2f}, max={max(vols):.2f}, avg={sum(vols)/len(vols):.2f}")

# 9. Very short hold times (potential issue)
instant = [t for t in trades if float(t.get('hold_time_minutes', 99)) < 0.1]
print(f"\n--- INSTANT CLOSES (<0.1 min) ---")
print(f"Count: {len(instant)}")
if instant:
    inst_loss = sum(1 for t in instant if t['outcome'] == 'LOSS')
    inst_profit = sum(float(t['profit_usd']) for t in instant)
    print(f"  Losses: {inst_loss}, USD: ${inst_profit:+.2f}")

# 10. Recent March trades
march_live = [t for t in trades if t['timestamp'][:7] == '2026-03']
print(f"\n--- MARCH 2026 DETAILED ---")
analyze_group("ALL_MARCH", march_live)
march_grid = [t for t in march_live if t.get('trade_type') == 'GRID']
march_tf = [t for t in march_live if t.get('trade_type') == 'TREND_FOLLOW']
if march_grid:
    analyze_group("MARCH_GRID", march_grid)
if march_tf:
    analyze_group("MARCH_TF", march_tf)

# 11. Grid lot sizes in March (checking for lot inflation)
print(f"\n--- MARCH GRID LOT SIZES ---")
for t in march_grid:
    print(f"  {t['timestamp'][:16]} vol={t['volume']} {t['outcome']:>9} ${float(t['profit_usd']):>+7.2f} regime={t.get('regime','?')}")
