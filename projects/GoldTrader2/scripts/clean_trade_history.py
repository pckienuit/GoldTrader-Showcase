"""
Trade History CSV Cleanup Script
Cleans live_trade_history.csv by:
1. Removing duplicate entries (based on ticket)
2. Fixing negative hold_time_minutes values
3. Filling missing session values from timestamp
"""
import csv
import os
import shutil
from datetime import datetime, time
from collections import defaultdict
import argparse

# Session time ranges (UTC)
SESSIONS = {
    'ASIA': (time(0, 0), time(8, 0)),
    'EUROPE': (time(8, 0), time(13, 0)),
    'EU-US OVERLAP': (time(13, 0), time(17, 0)),
    'US': (time(17, 0), time(22, 0)),
    'NIGHT': (time(22, 0), time(23, 59)),
}

def get_session_from_time(dt):
    """Determine session from datetime"""
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
        except:
            return 'UNKNOWN'
    
    t = dt.time()
    for session_name, (start, end) in SESSIONS.items():
        if start <= t < end:
            return session_name
    return 'UNKNOWN'

def clean_csv(input_path, output_path=None, dry_run=False):
    """
    Clean the trade history CSV file
    
    Args:
        input_path: Path to input CSV
        output_path: Path for cleaned CSV (default: input_path with .cleaned suffix)
        dry_run: If True, only show what would be done without making changes
    
    Returns:
        dict with cleanup statistics
    """
    if output_path is None:
        base, ext = os.path.splitext(input_path)
        output_path = f"{base}_cleaned{ext}"
    
    stats = {
        'total_rows': 0,
        'duplicates_removed': 0,
        'hold_time_fixed': 0,
        'session_filled': 0,
        'kept_rows': 0,
        'duplicate_tickets': [],
    }
    
    seen_tickets = set()
    cleaned_rows = []
    headers = None
    
    # Read and process
    print(f"\n{'='*60}")
    print("TRADE HISTORY CLEANUP")
    print(f"{'='*60}")
    print(f"Input:  {input_path}")
    print(f"Output: {output_path}")
    print(f"Mode:   {'DRY RUN (no changes)' if dry_run else 'LIVE'}")
    print(f"{'='*60}\n")
    
    with open(input_path, 'r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames
        
        for row in reader:
            stats['total_rows'] += 1
            ticket = row.get('ticket', '')
            
            # Skip duplicates
            if ticket and ticket != '0':
                if ticket in seen_tickets:
                    stats['duplicates_removed'] += 1
                    stats['duplicate_tickets'].append(ticket)
                    continue
                seen_tickets.add(ticket)
            
            # Fix negative hold_time_minutes
            hold_time_str = row.get('hold_time_minutes', '0')
            try:
                hold_time = float(hold_time_str)
                if hold_time < 0:
                    row['hold_time_minutes'] = '0'
                    stats['hold_time_fixed'] += 1
            except ValueError:
                pass
            
            # Fill missing session from timestamp
            if row.get('session', 'UNKNOWN') == 'UNKNOWN':
                timestamp = row.get('timestamp', '')
                if timestamp:
                    inferred_session = get_session_from_time(timestamp)
                    if inferred_session != 'UNKNOWN':
                        row['session'] = inferred_session
                        stats['session_filled'] += 1
            
            cleaned_rows.append(row)
            stats['kept_rows'] += 1
    
    # Print statistics
    print("CLEANUP STATISTICS:")
    print(f"  Total rows read:        {stats['total_rows']}")
    print(f"  Duplicates removed:     {stats['duplicates_removed']}")
    print(f"  Hold time fixed:        {stats['hold_time_fixed']}")
    print(f"  Session filled:         {stats['session_filled']}")
    print(f"  Rows after cleanup:     {stats['kept_rows']}")
    print()
    
    if stats['duplicates_removed'] > 0:
        print(f"DUPLICATE TICKETS (first 20):")
        for ticket in stats['duplicate_tickets'][:20]:
            print(f"  - {ticket}")
        if len(stats['duplicate_tickets']) > 20:
            print(f"  ... and {len(stats['duplicate_tickets']) - 20} more")
        print()
    
    # Write cleaned file
    if not dry_run:
        # Backup original
        backup_path = input_path + '.backup'
        if not os.path.exists(backup_path):
            shutil.copy2(input_path, backup_path)
            print(f"Created backup: {backup_path}")
        
        # Write cleaned
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            writer.writerows(cleaned_rows)
        
        print(f"Cleaned file written: {output_path}")
        
        # Optionally replace original
        if output_path != input_path:
            print(f"\nTo replace original with cleaned file, run:")
            print(f"  copy \"{output_path}\" \"{input_path}\"")
    else:
        print("DRY RUN - No files modified")
    
    print(f"\n{'='*60}")
    return stats

def main():
    parser = argparse.ArgumentParser(description='Clean trade history CSV')
    parser.add_argument('--input', '-i', 
                        default='logs/live_trade_history.csv',
                        help='Input CSV file path')
    parser.add_argument('--output', '-o',
                        help='Output CSV file path (default: input_cleaned.csv)')
    parser.add_argument('--dry-run', '-n', action='store_true',
                        help='Show what would be done without making changes')
    parser.add_argument('--replace', '-r', action='store_true',
                        help='Replace original file after cleanup')
    
    args = parser.parse_args()
    
    # Resolve paths
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    
    input_path = args.input
    if not os.path.isabs(input_path):
        input_path = os.path.join(project_dir, input_path)
    
    output_path = args.output
    if output_path and not os.path.isabs(output_path):
        output_path = os.path.join(project_dir, output_path)
    
    if not os.path.exists(input_path):
        print(f"ERROR: Input file not found: {input_path}")
        return 1
    
    stats = clean_csv(input_path, output_path, args.dry_run)
    
    # Replace original if requested
    if args.replace and not args.dry_run and output_path:
        shutil.copy2(output_path, input_path)
        print(f"Original file replaced with cleaned version")
    
    return 0

if __name__ == '__main__':
    exit(main())
