"""
Data Cleanup Script for Trade History

This script fixes the corrupted trade history data by:
1. Removing duplicate records (same position_id or same entry/exit/timestamp)
2. Removing invalid ticket=0 records without valid position_id
3. Recalculating profit_pips from entry_price and exit_price for consistency
4. Backing up original file before modifications

Usage:
    python scripts/fix_trade_history.py [--dry-run] [--backup-dir BACKUP_DIR]
    
Options:
    --dry-run: Show what would be changed without actually modifying files
    --backup-dir: Directory to store backup files (default: logs/backups)
"""

import csv
import os
import shutil
from datetime import datetime
from collections import defaultdict
import argparse

def backup_files(csv_path, jsonl_path, backup_dir):
    """Create backup of original files"""
    os.makedirs(backup_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    csv_backup = os.path.join(backup_dir, f"live_trade_history_{timestamp}.csv")
    jsonl_backup = os.path.join(backup_dir, f"live_trade_history_{timestamp}.jsonl")
    
    if os.path.exists(csv_path):
        shutil.copy2(csv_path, csv_backup)
        print(f"✓ Backed up CSV to: {csv_backup}")
    
    if os.path.exists(jsonl_path):
        shutil.copy2(jsonl_path, jsonl_backup)
        print(f"✓ Backed up JSONL to: {jsonl_backup}")
    
    return csv_backup, jsonl_backup

def calculate_profit_pips(entry_price, exit_price, trade_type):
    """Calculate profit in pips from price difference"""
    if trade_type == 'BUY':
        return (exit_price - entry_price) * 100
    else:  # SELL
        return (entry_price - exit_price) * 100

def is_duplicate(record1, record2, tolerance=0.001):
    """Check if two records are duplicates"""
    # Same position_id
    if record1.get('position_id') and record2.get('position_id'):
        if record1['position_id'] == record2['position_id']:
            return True
    
    # Same entry, exit, timestamp (with tolerance)
    try:
        same_entry = abs(float(record1.get('entry_price', 0)) - float(record2.get('entry_price', 0))) < tolerance
        same_exit = abs(float(record1.get('exit_price', 0)) - float(record2.get('exit_price', 0))) < tolerance
        same_volume = abs(float(record1.get('volume', 0)) - float(record2.get('volume', 0))) < 0.001
        same_type = record1.get('type') == record2.get('type')
        
        # Timestamps within 1 second
        timestamp1 = record1.get('timestamp', '')
        timestamp2 = record2.get('timestamp', '')
        same_time = timestamp1[:19] == timestamp2[:19]  # Compare up to seconds
        
        if same_entry and same_exit and same_volume and same_type and same_time:
            return True
    except (ValueError, TypeError):
        pass
    
    return False

def clean_trade_history(csv_path, dry_run=False):
    """Clean up the trade history CSV file"""
    if not os.path.exists(csv_path):
        print(f"❌ File not found: {csv_path}")
        return False
    
    print(f"\n📊 Reading trade history from: {csv_path}")
    
    # Read all records
    records = []
    with open(csv_path, 'r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        for row in reader:
            records.append(row)
    
    original_count = len(records)
    print(f"   Original records: {original_count}")
    
    # Statistics
    stats = {
        'duplicates_removed': 0,
        'ticket_0_removed': 0,
        'profit_pips_recalculated': 0,
        'invalid_data_removed': 0
    }
    
    # Clean records
    cleaned_records = []
    position_ids_seen = set()
    
    for i, record in enumerate(records):
        # Skip if duplicate by position_id
        position_id = record.get('position_id', '').strip()
        if position_id and position_id != '0':
            if position_id in position_ids_seen:
                stats['duplicates_removed'] += 1
                print(f"   [DUP] Removing duplicate position_id={position_id}")
                continue
            position_ids_seen.add(position_id)
        
        # Skip if duplicate by content (check against last 100 records for performance)
        is_dup = False
        check_start = max(0, len(cleaned_records) - 100)
        for prev_record in cleaned_records[check_start:]:
            if is_duplicate(record, prev_record):
                stats['duplicates_removed'] += 1
                print(f"   [DUP] Removing content duplicate at row {i+2}")
                is_dup = True
                break
        if is_dup:
            continue
        
        # Skip ticket=0 without valid position_id
        ticket = record.get('ticket', '').strip()
        if (not ticket or ticket == '0') and (not position_id or position_id == '0'):
            stats['ticket_0_removed'] += 1
            print(f"   [INVALID] Removing invalid record (ticket=0, position_id=0) at row {i+2}")
            continue
        
        # Recalculate profit_pips for consistency
        try:
            entry_price = float(record.get('entry_price', 0))
            exit_price = float(record.get('exit_price', 0))
            trade_type = record.get('type', 'BUY')
            
            if entry_price > 0 and exit_price > 0:
                calculated_pips = calculate_profit_pips(entry_price, exit_price, trade_type)
                original_pips = float(record.get('profit_pips', 0))
                
                # If difference is significant, update it
                if abs(calculated_pips - original_pips) > 0.5:
                    record['profit_pips'] = f"{calculated_pips:.1f}"
                    stats['profit_pips_recalculated'] += 1
        except (ValueError, TypeError):
            pass
        
        cleaned_records.append(record)
    
    final_count = len(cleaned_records)
    removed = original_count - final_count
    
    print(f"\n📈 Cleanup Results:")
    print(f"   Original records: {original_count}")
    print(f"   Final records: {final_count}")
    print(f"   Removed: {removed} ({removed/original_count*100:.1f}%)")
    print(f"\n   Details:")
    print(f"   - Duplicates removed: {stats['duplicates_removed']}")
    print(f"   - Ticket=0 removed: {stats['ticket_0_removed']}")
    print(f"   - Profit pips recalculated: {stats['profit_pips_recalculated']}")
    
    if dry_run:
        print(f"\n🔍 DRY RUN - No changes made")
        return True
    
    # Write cleaned data
    temp_path = csv_path + ".tmp"
    with open(temp_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(cleaned_records)
    
    # Replace original
    shutil.move(temp_path, csv_path)
    print(f"\n✓ Successfully cleaned trade history!")
    
    return True

def main():
    parser = argparse.ArgumentParser(description='Clean up trade history data')
    parser.add_argument('--dry-run', action='store_true', 
                       help='Show what would be changed without modifying files')
    parser.add_argument('--backup-dir', default='logs/backups',
                       help='Directory to store backup files')
    args = parser.parse_args()
    
    # Paths
    logs_dir = "logs"
    csv_path = os.path.join(logs_dir, "live_trade_history.csv")
    jsonl_path = os.path.join(logs_dir, "live_trade_history.jsonl")
    
    print("=" * 70)
    print("  Trade History Data Cleanup Script")
    print("=" * 70)
    
    if not args.dry_run:
        # Create backup
        print(f"\n📦 Creating backup...")
        backup_files(csv_path, jsonl_path, args.backup_dir)
    else:
        print(f"\n🔍 Running in DRY-RUN mode (no changes will be made)")
    
    # Clean CSV
    success = clean_trade_history(csv_path, dry_run=args.dry_run)
    
    if success and not args.dry_run:
        print(f"\n✅ Cleanup complete! Your trade history has been fixed.")
        print(f"   Backup files are in: {args.backup_dir}")
    elif success:
        print(f"\n💡 Run without --dry-run to apply these changes")
    
    print("=" * 70)

if __name__ == "__main__":
    main()
