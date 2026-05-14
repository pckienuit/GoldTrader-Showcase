"""
Remove duplicate trades from live_trade_history.csv and live_trade_history.jsonl.
Backs up originals before modifying, then recalculates trade_summary.json.
"""
import csv
import json
import os
import shutil
from datetime import datetime

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
CSV_PATH = os.path.join(LOG_DIR, "live_trade_history.csv")
JSONL_PATH = os.path.join(LOG_DIR, "live_trade_history.jsonl")
SUMMARY_PATH = os.path.join(LOG_DIR, "trade_summary.json")
BACKUP_DIR = os.path.join(LOG_DIR, "backups")


def backup_files():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    for path in [CSV_PATH, JSONL_PATH, SUMMARY_PATH]:
        if os.path.exists(path):
            name = os.path.basename(path)
            dest = os.path.join(BACKUP_DIR, f"{name}.bak_{ts}")
            shutil.copy2(path, dest)
            print(f"  Backed up {name} -> {dest}")


def dedup_csv():
    if not os.path.exists(CSV_PATH):
        print("CSV file not found, skipping.")
        return 0, 0

    with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        rows = list(reader)

    total = len(rows)
    seen_keys = set()
    unique_rows = []

    for row in rows:
        ticket = row.get("ticket", "")
        position_id = row.get("position_id", "")
        profit = row.get("profit_usd", "0")

        # Primary key: position_id (most reliable MT5 identifier)
        if position_id and position_id not in ("0", "None", ""):
            key = f"pos_{position_id}"
        elif ticket and ticket not in ("0", "None", ""):
            # Composite fallback: ticket + profit to handle edge cases
            key = f"tkt_{ticket}_{profit}"
        else:
            # No identifiers — keep the row (rare edge case)
            unique_rows.append(row)
            continue

        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique_rows.append(row)

    duplicates = total - len(unique_rows)

    # Rewrite CSV
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(unique_rows)

    return total, duplicates


def dedup_jsonl():
    if not os.path.exists(JSONL_PATH):
        print("JSONL file not found, skipping.")
        return 0, 0

    with open(JSONL_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()

    total = len(lines)
    seen_keys = set()
    unique_lines = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            unique_lines.append(line)
            continue

        position_id = str(record.get("position_id", ""))
        ticket = str(record.get("ticket", ""))
        profit = str(record.get("profit_usd", "0"))

        if position_id and position_id not in ("0", "None", ""):
            key = f"pos_{position_id}"
        elif ticket and ticket not in ("0", "None", ""):
            key = f"tkt_{ticket}_{profit}"
        else:
            unique_lines.append(line)
            continue

        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique_lines.append(line)

    duplicates = total - len(unique_lines)

    with open(JSONL_PATH, "w", encoding="utf-8") as f:
        for line in unique_lines:
            f.write(line + "\n")

    return total, duplicates


def recalculate_summary():
    """Rebuild trade_summary.json from deduplicated CSV."""
    if not os.path.exists(CSV_PATH):
        print("CSV not found, cannot recalculate summary.")
        return

    with open(CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    summary = {
        "total_trades": 0,
        "wins": 0,
        "losses": 0,
        "breakeven": 0,
        "total_profit_usd": 0.0,
        "total_profit_pips": 0.0,
        "max_win_usd": 0.0,
        "max_loss_usd": 0.0,
        "consecutive_wins": 0,
        "consecutive_losses": 0,
        "max_consecutive_wins": 0,
        "max_consecutive_losses": 0,
        "current_streak_type": None,
        "current_streak_count": 0,
        "grid_trades": {"count": 0, "wins": 0, "profit_usd": 0.0},
        "tf_trades": {"count": 0, "wins": 0, "profit_usd": 0.0},
        "last_updated": None,
        "first_trade_date": None,
        "last_trade_date": None,
    }

    for row in rows:
        try:
            profit_usd = float(row.get("profit_usd", 0))
        except (ValueError, TypeError):
            profit_usd = 0.0
        try:
            profit_pips = float(row.get("profit_pips", 0))
        except (ValueError, TypeError):
            profit_pips = 0.0

        if profit_usd > 0.5:
            outcome = "WIN"
        elif profit_usd < -0.5:
            outcome = "LOSS"
        else:
            outcome = "BREAKEVEN"

        trade_type = row.get("trade_type", "OTHER")
        timestamp = row.get("timestamp", "")

        summary["total_trades"] += 1
        summary["total_profit_usd"] += profit_usd
        summary["total_profit_pips"] += profit_pips

        if outcome == "WIN":
            summary["wins"] += 1
        elif outcome == "LOSS":
            summary["losses"] += 1
        else:
            summary["breakeven"] += 1

        if profit_usd > summary["max_win_usd"]:
            summary["max_win_usd"] = profit_usd
        if profit_usd < summary["max_loss_usd"]:
            summary["max_loss_usd"] = profit_usd

        # Streak tracking
        if outcome in ("WIN", "LOSS"):
            if summary["current_streak_type"] == outcome:
                summary["current_streak_count"] += 1
            else:
                summary["current_streak_type"] = outcome
                summary["current_streak_count"] = 1

            if outcome == "WIN" and summary["current_streak_count"] > summary["max_consecutive_wins"]:
                summary["max_consecutive_wins"] = summary["current_streak_count"]
            elif outcome == "LOSS" and summary["current_streak_count"] > summary["max_consecutive_losses"]:
                summary["max_consecutive_losses"] = summary["current_streak_count"]

        # Trade type stats
        if trade_type == "GRID":
            summary["grid_trades"]["count"] += 1
            summary["grid_trades"]["profit_usd"] += profit_usd
            if outcome == "WIN":
                summary["grid_trades"]["wins"] += 1
        elif trade_type == "TREND_FOLLOW":
            summary["tf_trades"]["count"] += 1
            summary["tf_trades"]["profit_usd"] += profit_usd
            if outcome == "WIN":
                summary["tf_trades"]["wins"] += 1

        if not summary["first_trade_date"]:
            summary["first_trade_date"] = timestamp
        summary["last_trade_date"] = timestamp

    summary["total_profit_usd"] = round(summary["total_profit_usd"], 2)
    summary["total_profit_pips"] = round(summary["total_profit_pips"], 2)
    summary["max_win_usd"] = round(summary["max_win_usd"], 2)
    summary["max_loss_usd"] = round(summary["max_loss_usd"], 2)
    summary["grid_trades"]["profit_usd"] = round(summary["grid_trades"]["profit_usd"], 2)
    summary["tf_trades"]["profit_usd"] = round(summary["tf_trades"]["profit_usd"], 2)
    summary["last_updated"] = datetime.now().isoformat()

    with open(SUMMARY_PATH, "w") as f:
        json.dump(summary, f, indent=2)

    total = summary["wins"] + summary["losses"]
    wr = round(summary["wins"] / total * 100, 2) if total else 0.0
    print(f"  Summary recalculated: {summary['total_trades']} trades, "
          f"WR={wr}%, P&L=${summary['total_profit_usd']:.2f}")


def main():
    print("=" * 60)
    print("  Trade History Duplicate Cleanup")
    print("=" * 60)

    print("\n[1/4] Backing up files...")
    backup_files()

    print("\n[2/4] Deduplicating CSV...")
    csv_total, csv_dupes = dedup_csv()
    print(f"  CSV: {csv_total} rows -> {csv_total - csv_dupes} unique ({csv_dupes} duplicates removed)")

    print("\n[3/4] Deduplicating JSONL...")
    jsonl_total, jsonl_dupes = dedup_jsonl()
    print(f"  JSONL: {jsonl_total} lines -> {jsonl_total - jsonl_dupes} unique ({jsonl_dupes} duplicates removed)")

    print("\n[4/4] Recalculating trade summary...")
    recalculate_summary()

    print("\n" + "=" * 60)
    print("  Cleanup complete!")
    print("=" * 60)


if __name__ == "__main__":
    main()
