"""Deep analysis of instant closes, lot sizing, overtrading"""
import csv
from collections import defaultdict
from datetime import datetime

trades = []
with open('logs/live_trade_history.csv') as f:
    reader = csv.DictReader(f)
    for row in reader:
        trades.append(row)

# Instant closes detail
print('=== INSTANT CLOSES (<0.1 min) BY TRADE TYPE ===')
instant = [t for t in trades if float(t.get('hold_time_minutes', 99)) < 0.1]
by_type = defaultdict(list)
for t in instant:
    by_type[t.get('trade_type', '?')].append(t)

for tp, group in sorted(by_type.items()):
    losses = sum(1 for t in group if t['outcome'] == 'LOSS')
    usd = sum(float(t['profit_usd']) for t in group)
    print(f'  {tp}: {len(group)} trades, {losses} losses, ${usd:+.2f}')

# Grid lot sizing over time
print('\n=== GRID TRADES (last 30) ===')
grid = [t for t in trades if t.get('trade_type') == 'GRID']
for t in grid[-30:]:
    ts = t['timestamp'][:16]
    vol = t['volume']
    out = t['outcome']
    usd = float(t['profit_usd'])
    hold = float(t.get('hold_time_minutes', 0))
    regime = t.get('regime', '?')
    print(f'  {ts} vol={vol} {out:>9} ${usd:>+7.2f} hold={hold:.1f}m {regime}')

# TF lot sizing over time
print('\n=== TF TRADES (last 30) ===')
tft = [t for t in trades if t.get('trade_type') == 'TREND_FOLLOW']
for t in tft[-30:]:
    ts = t['timestamp'][:16]
    vol = t['volume']
    out = t['outcome']
    usd = float(t['profit_usd'])
    hold = float(t.get('hold_time_minutes', 0))
    print(f'  {ts} vol={vol} {out:>9} ${usd:>+7.2f} hold={hold:.1f}m')

# Check for rapid fire loss clusters
print('\n=== RAPID LOSS CLUSTERS (4+ losses in 30min) ===')
for i in range(5, len(trades)):
    t0 = datetime.fromisoformat(trades[i-5]['timestamp'])
    t1 = datetime.fromisoformat(trades[i]['timestamp'])
    diff = (t1 - t0).total_seconds() / 60
    if diff < 30:
        window = trades[i-5:i+1]
        losses = sum(1 for t in window if t['outcome'] == 'LOSS')
        if losses >= 4:
            usd_sum = sum(float(t['profit_usd']) for t in window)
            ts_start = trades[i-5]['timestamp'][:16]
            ts_end = trades[i]['timestamp'][:16]
            print(f'  {ts_start} -> {ts_end}: {diff:.0f}min, {losses}/6 losses, ${usd_sum:+.2f}')

# Grid trades during dangerous hours
print('\n=== GRID DURING DANGEROUS HOURS [2,4,5,6] ===')
dangerous = {2, 4, 5, 6}
for t in grid:
    hr = int(t['timestamp'][11:13])
    if hr in dangerous:
        ts = t['timestamp'][:16]
        vol = t['volume']
        out = t['outcome']
        usd = float(t['profit_usd'])
        print(f'  {ts} vol={vol} {out:>9} ${usd:>+7.2f}')

# Summary: February vs March
print('\n=== FEB vs MARCH COMPARISON ===')
for month, label in [('2026-02', 'FEB'), ('2026-03', 'MAR')]:
    m_trades = [t for t in trades if t['timestamp'][:7] == month]
    wins = sum(1 for t in m_trades if t['outcome'] == 'WIN')
    losses = sum(1 for t in m_trades if t['outcome'] == 'LOSS')
    usd = sum(float(t['profit_usd']) for t in m_trades)
    pips = sum(float(t['profit_pips']) for t in m_trades)
    instant_ct = sum(1 for t in m_trades if float(t.get('hold_time_minutes', 99)) < 0.1)
    wr = wins / (wins + losses) * 100 if wins + losses > 0 else 0
    avg_vol = sum(float(t['volume']) for t in m_trades) / len(m_trades) if m_trades else 0
    print(f'  {label}: {len(m_trades)} trades, WR={wr:.1f}%, ${usd:+.2f}, {pips:+.0f} pips')
    print(f'       Instant closes: {instant_ct}, Avg lot: {avg_vol:.3f}')
