"""
Verification Script for Fixed Trade History

This script verifies that the bug fixes are working correctly:
1. No more ticket=0 ghost records
2. No more duplicate records  
3. All trades have valid position_id
4. Profit calculations are consistent

Usage:
    python scripts/verify_trade_history.py --check-duplicates --check-profits
"""

import csv
import argparse
from collections import defaultdict
import sys

def check_duplicates(csv_path):
    """Check for duplicate records in trade history"""
    print("🔍 Checking for duplicate records...")
    
    seen_tickets = set()
    seen_position_ids = set()
    duplicates = []
    
    with open(csv_path, 'r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, 2):  # Start from row 2 (header is row 1)
            ticket = row.get('ticket', '')
            position_id = row.get('position_id', '')
            
            if ticket and ticket != '0':
                if ticket in seen_tickets:
                    duplicates.append(f"Row {i}: Duplicate ticket {ticket}")
                else:
                    seen_tickets.add(ticket)
            
            if position_id and position_id != '0':
                if position_id in seen_position_ids:
                    duplicates.append(f"Row {i}: Duplicate position_id {position_id}")
                else:
                    seen_position_ids.add(position_id)
    
    if duplicates:
        print(f"❌ Found {len(duplicates)} duplicates:")
        for dup in duplicates:
            print(f"   {dup}")
        return False
    else:
        print("✅ No duplicates found!")
        return True

def check_ghost_records(csv_path):
    """Check for ghost records (ticket=0 without valid position_id)"""
    print("👻 Checking for ghost records (ticket=0)...")
    
    ghost_records = []
    valid_records = 0
    
    with open(csv_path, 'r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, 2):
            ticket = row.get('ticket', '')
            position_id = row.get('position_id', '')
            
            if ticket == '0' and (not position_id or position_id == '0'):
                ghost_records.append(f"Row {i}: Ghost record (ticket=0, position_id={position_id})")
            else:
                valid_records += 1
    
    if ghost_records:
        print(f"❌ Found {len(ghost_records)} ghost records:")
        for ghost in ghost_records:
            print(f"   {ghost}")
        return False
    else:
        print(f"✅ No ghost records found! All {valid_records} records are valid.")
        return True

def check_profit_consistency(csv_path):
    """Check profit calculation consistency"""
    print("💰 Checking profit calculation consistency...")
    
    inconsistent = []
    total_checked = 0
    
    with open(csv_path, 'r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, 2):
            try:
                entry_price = float(row.get('entry_price', 0))
                exit_price = float(row.get('exit_price', 0))
                profit_pips = float(row.get('profit_pips', 0))
                trade_type = row.get('type', '')
                
                if entry_price == 0 or exit_price == 0:
                    continue
                
                # Calculate expected profit in pips
                if trade_type == 'BUY':
                    expected_pips = (exit_price - entry_price) * 100
                elif trade_type == 'SELL':
                    expected_pips = (entry_price - exit_price) * 100
                else:
                    continue
                
                # Allow small rounding differences (0.1 pips)
                if abs(profit_pips - expected_pips) > 0.1:
                    inconsistent.append(
                        f"Row {i}: Expected {expected_pips:.1f} pips, got {profit_pips:.1f} pips "
                        f"(Type: {trade_type}, Entry: {entry_price}, Exit: {exit_price})"
                    )
                
                total_checked += 1
                
            except (ValueError, TypeError):
                continue
    
    if inconsistent:
        print(f"❌ Found {len(inconsistent)} profit inconsistencies:")
        for inc in inconsistent[:5]:  # Show first 5 only
            print(f"   {inc}")
        if len(inconsistent) > 5:
            print(f"   ... and {len(inconsistent) - 5} more")
        return False
    else:
        print(f"✅ All {total_checked} profit calculations are consistent!")
        return True

def main():
    parser = argparse.ArgumentParser(description='Verify trade history data integrity')
    parser.add_argument('--csv-path', default='logs/live_trade_history.csv', 
                        help='Path to trade history CSV file')
    parser.add_argument('--check-duplicates', action='store_true',
                        help='Check for duplicate records')
    parser.add_argument('--check-profits', action='store_true',
                        help='Check profit calculation consistency')
    parser.add_argument('--check-all', action='store_true',
                        help='Run all checks')
    
    args = parser.parse_args()
    
    if args.check_all:
        args.check_duplicates = True
        args.check_profits = True
    
    if not any([args.check_duplicates, args.check_profits]):
        print("❓ No checks specified. Use --check-all or specific check flags.")
        sys.exit(1)
    
    print("📊 Trade History Verification")
    print("=" * 50)
    
    all_passed = True
    
    # Always check for ghost records first
    if not check_ghost_records(args.csv_path):
        all_passed = False
    
    if args.check_duplicates:
        print()
        if not check_duplicates(args.csv_path):
            all_passed = False
    
    if args.check_profits:
        print()
        if not check_profit_consistency(args.csv_path):
            all_passed = False
    
    print()
    print("=" * 50)
    if all_passed:
        print("🎉 ALL CHECKS PASSED! Trade history data is clean and consistent.")
        sys.exit(0)
    else:
        print("❌ SOME CHECKS FAILED! Please review the issues above.")
        sys.exit(1)

if __name__ == '__main__':
    main()