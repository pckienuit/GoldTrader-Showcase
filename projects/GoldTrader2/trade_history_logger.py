"""
Trade History Logger for Live Trading
Logs all closed trades with detailed information for analysis
"""
import csv
import json
import logging
import os
from datetime import datetime
from typing import Dict, List

from models.trades import TradeRecord

logger = logging.getLogger('GoldGridBot')

class TradeHistoryLogger:
    """
    Logs live trade history to JSON and CSV files for analysis
    """
    
    def __init__(self, log_dir: str = "logs"):
        self.log_dir = log_dir
        self.json_path = os.path.join(log_dir, "live_trade_history.jsonl")
        self.csv_path = os.path.join(log_dir, "live_trade_history.csv")
        self.summary_path = os.path.join(log_dir, "trade_summary.json")
        
        # Track logged tickets AND position_ids to prevent duplicates within session
        self._logged_tickets = set()
        self._logged_position_ids = set()
        self._logged_composite_keys = set()  # (ticket, profit_usd) for edge-case dedup
        self._load_all_existing_trades()  # Load ALL tickets/position_ids from file
        
        # Ensure log directory exists
        os.makedirs(log_dir, exist_ok=True)
        
        # Initialize CSV with headers if not exists
        self._ensure_csv_headers()
        
        # Load existing summary
        self.summary = self._load_summary()
        
        logger.info(f"TradeHistoryLogger initialized. Log dir: {log_dir}")
    
    def _load_all_existing_trades(self):
        """Load ALL ticket numbers, position_ids, and composite keys from CSV to prevent duplicates on restart"""
        try:
            if os.path.exists(self.csv_path):
                with open(self.csv_path, 'r', newline='', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        ticket = row.get('ticket', '')
                        if ticket and ticket != '0' and ticket != 'None':
                            self._logged_tickets.add(str(ticket))
                        position_id = row.get('position_id', '')
                        if position_id and position_id != '0' and position_id != 'None':
                            self._logged_position_ids.add(str(position_id))
                        # Build composite key (ticket + rounded profit) for edge-case dedup
                        profit_str = row.get('profit_usd', '0')
                        try:
                            profit_rounded = round(float(profit_str), 2)
                        except (ValueError, TypeError):
                            profit_rounded = 0.0
                        if ticket and ticket != '0' and ticket != 'None':
                            self._logged_composite_keys.add((str(ticket), profit_rounded))
                logger.info(
                    f"Loaded {len(self._logged_tickets)} tickets, "
                    f"{len(self._logged_position_ids)} position_ids, "
                    f"{len(self._logged_composite_keys)} composite keys for dedup"
                )
        except Exception as e:
            logger.warning(f"Failed to load existing trades: {e}")
    
    def _ensure_csv_headers(self):
        """Create CSV file with headers if it doesn't exist or validate existing headers"""
        expected_headers = TradeRecord.headers()

        if not os.path.exists(self.csv_path):
            with open(self.csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(expected_headers)
            logger.info("Created new CSV file with headers")
            return

        try:
            with open(self.csv_path, 'r', newline='', encoding='utf-8') as f:
                reader = csv.reader(f)
                first_row = next(reader, None)
                if first_row != expected_headers:
                    logger.warning(
                        f"CSV header mismatch detected. Expected: {expected_headers}, Got: {first_row}. "
                        "File will continue without header rewrite to prevent duplicates."
                    )
        except Exception as e:
            logger.warning(f"Could not validate CSV headers: {e}")
    
    def _load_summary(self) -> Dict:
        """Load existing summary statistics"""
        default_summary = {
            'total_trades': 0,
            'wins': 0,
            'losses': 0,
            'breakeven': 0,
            'total_profit_usd': 0.0,
            'total_profit_pips': 0.0,
            'max_win_usd': 0.0,
            'max_loss_usd': 0.0,
            'consecutive_wins': 0,
            'consecutive_losses': 0,
            'max_consecutive_wins': 0,
            'max_consecutive_losses': 0,
            'current_streak_type': None,  # 'WIN' or 'LOSS'
            'current_streak_count': 0,
            'grid_trades': {'count': 0, 'wins': 0, 'profit_usd': 0.0},
            'tf_trades': {'count': 0, 'wins': 0, 'profit_usd': 0.0},
            'last_updated': None,
            'first_trade_date': None,
            'last_trade_date': None
        }
        
        try:
            if os.path.exists(self.summary_path):
                with open(self.summary_path, 'r') as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load trade summary: {e}")
        
        return default_summary
    
    def _save_summary(self):
        """Save summary statistics to file"""
        try:
            self.summary['last_updated'] = datetime.now().isoformat()
            with open(self.summary_path, 'w') as f:
                json.dump(self.summary, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save trade summary: {e}")

    def _calculate_hold_time(self, open_time, close_time) -> float:
        """Calculate hold time in minutes with safe conversions"""
        if not open_time or not close_time:
            return 0.0

        if isinstance(open_time, str):
            try:
                open_time = datetime.fromisoformat(open_time.replace('Z', '+00:00'))
            except Exception:
                open_time = None
        elif isinstance(open_time, (int, float)):
            open_time = datetime.fromtimestamp(open_time)

        if isinstance(close_time, str):
            try:
                close_time = datetime.fromisoformat(close_time.replace('Z', '+00:00'))
            except Exception:
                close_time = datetime.now()
        elif isinstance(close_time, (int, float)):
            close_time = datetime.fromtimestamp(close_time)

        if not open_time or not close_time:
            return 0.0

        if getattr(open_time, 'tzinfo', None):
            open_time = open_time.replace(tzinfo=None)
        if getattr(close_time, 'tzinfo', None):
            close_time = close_time.replace(tzinfo=None)

        return max(0, (close_time - open_time).total_seconds() / 60)
    
    def log_trade(self, trade_info: Dict):
        """
        Log a closed trade
        
        trade_info should contain:
        - ticket: MT5 ticket number
        - symbol: trading symbol
        - type: 'BUY' or 'SELL'
        - volume: lot size
        - entry_price: entry price
        - exit_price: exit price (optional, calculated if not provided)
        - sl: stop loss price
        - tp: take profit price
        - profit_usd: profit in USD
        - profit_pips: profit in pips
        - comment: order comment
        - magic: magic number
        - open_time: when trade was opened
        - close_time: when trade was closed
        """
        try:
            timestamp = datetime.now()
            ticket = trade_info.get('ticket')
            position_id = trade_info.get('position_id')

            # DUPLICATE PREVENTION: Skip if position_id OR ticket already logged
            if position_id and str(position_id) in self._logged_position_ids:
                logger.debug(f"Skipping duplicate trade position_id={position_id}")
                return None
            if ticket and str(ticket) in self._logged_tickets:
                logger.debug(f"Skipping duplicate trade ticket={ticket}")
                return None

            # Composite key check: catch edge cases where ticket differs but trade is same
            profit_usd_raw = trade_info.get('profit_usd', 0.0)
            composite_key = (str(ticket), round(float(profit_usd_raw), 2)) if ticket else None
            if composite_key and composite_key in self._logged_composite_keys:
                logger.debug(f"Skipping duplicate trade composite_key={composite_key}")
                return None

            profit_usd = trade_info.get('profit_usd', 0.0)
            profit_pips = trade_info.get('profit_pips', 0.0)

            if profit_usd > 0.5:  # Consider small profits as breakeven
                outcome = 'WIN'
            elif profit_usd < -0.5:
                outcome = 'LOSS'
            else:
                outcome = 'BREAKEVEN'

            comment = trade_info.get('comment', '')
            upper_comment = comment.upper()
            if 'TF_' in upper_comment or 'TF ' in upper_comment or 'STRONG_TREND' in upper_comment:
                trade_type = 'TREND_FOLLOW'
            elif 'GRID_' in upper_comment or upper_comment.startswith('GBUY') or upper_comment.startswith('GSEL'):
                trade_type = 'GRID'
            else:
                trade_type = 'OTHER'

            hold_time_minutes = self._calculate_hold_time(
                trade_info.get('open_time'), trade_info.get('close_time', timestamp)
            )

            normalized_info = {
                **trade_info,
                'outcome': outcome,
                'trade_type': trade_type,
                'hold_time_minutes': hold_time_minutes,
                'regime': trade_info.get('regime') or 'SIDEWAYS',  # Default to SIDEWAYS, never NOT_TRACKED
                'session': trade_info.get('session') or 'ASIA',     # Default to ASIA, never NOT_TRACKED
            }

            try:
                record_obj = TradeRecord.from_trade_info(normalized_info, timestamp=timestamp)
            except ValueError as exc:
                logger.warning(f"Skipping trade due to validation: {exc}")
                return None

            record = record_obj.to_dict()

            with open(self.json_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(record) + '\n')

            with open(self.csv_path, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow(record_obj.to_csv_row())

            if ticket:
                self._logged_tickets.add(str(ticket))
            if position_id:
                self._logged_position_ids.add(str(position_id))
            if ticket:
                self._logged_composite_keys.add((str(ticket), round(float(profit_usd), 2)))

            self._update_summary(record)

            logger.info(
                f"TRADE LOGGED: #{record['ticket']} {record['type']} | "
                f"Outcome: {outcome} | Profit: ${profit_usd:.2f} ({profit_pips:.1f} pips) | "
                f"Type: {trade_type} | Hold: {hold_time_minutes:.1f} min"
            )

            # Send to cloud (Supabase) for real-time monitoring
            try:
                from cloud_reporter import get_cloud_reporter
                cloud = get_cloud_reporter()
                if cloud.enabled:
                    cloud.log_trade(record)
            except Exception as e:
                logger.debug(f"Cloud trade sync failed: {e}")

            return record

        except Exception as e:
            logger.error(f"Failed to log trade: {e}")
            return None
    
    def _update_summary(self, record: Dict):
        """Update summary statistics with new trade"""
        try:
            outcome = record['outcome']
            profit_usd = record.get('profit_usd', 0.0)
            profit_pips = record.get('profit_pips', 0.0)
            trade_type = record.get('trade_type', 'OTHER')
            
            # Update totals
            self.summary['total_trades'] += 1
            self.summary['total_profit_usd'] += profit_usd
            self.summary['total_profit_pips'] += profit_pips
            
            # Update outcome counts
            if outcome == 'WIN':
                self.summary['wins'] += 1
            elif outcome == 'LOSS':
                self.summary['losses'] += 1
            else:
                self.summary['breakeven'] += 1
            
            # Update max win/loss
            if profit_usd > self.summary['max_win_usd']:
                self.summary['max_win_usd'] = profit_usd
            if profit_usd < self.summary['max_loss_usd']:
                self.summary['max_loss_usd'] = profit_usd
            
            # Update streak
            if outcome in ['WIN', 'LOSS']:
                if self.summary['current_streak_type'] == outcome:
                    self.summary['current_streak_count'] += 1
                else:
                    self.summary['current_streak_type'] = outcome
                    self.summary['current_streak_count'] = 1
                
                # Update max streaks
                if outcome == 'WIN':
                    if self.summary['current_streak_count'] > self.summary['max_consecutive_wins']:
                        self.summary['max_consecutive_wins'] = self.summary['current_streak_count']
                else:
                    if self.summary['current_streak_count'] > self.summary['max_consecutive_losses']:
                        self.summary['max_consecutive_losses'] = self.summary['current_streak_count']
            
            # Update by trade type
            if trade_type == 'GRID':
                self.summary['grid_trades']['count'] += 1
                self.summary['grid_trades']['profit_usd'] += profit_usd
                if outcome == 'WIN':
                    self.summary['grid_trades']['wins'] += 1
            elif trade_type == 'TREND_FOLLOW':
                self.summary['tf_trades']['count'] += 1
                self.summary['tf_trades']['profit_usd'] += profit_usd
                if outcome == 'WIN':
                    self.summary['tf_trades']['wins'] += 1
            
            # Update dates
            if not self.summary['first_trade_date']:
                self.summary['first_trade_date'] = record['timestamp']
            self.summary['last_trade_date'] = record['timestamp']
            
            # Save summary
            self._save_summary()
            
        except Exception as e:
            logger.error(f"Failed to update trade summary: {e}")
    
    def get_summary(self) -> Dict:
        """Get current trade summary statistics"""
        summary = self.summary.copy()
        
        # Calculate win rate
        total = summary.get('wins', 0) + summary.get('losses', 0)
        if total > 0:
            summary['win_rate'] = round(summary['wins'] / total * 100, 2)
        else:
            summary['win_rate'] = 0.0
        
        # Calculate average profit
        if summary['total_trades'] > 0:
            summary['avg_profit_usd'] = round(
                summary['total_profit_usd'] / summary['total_trades'], 2
            )
        else:
            summary['avg_profit_usd'] = 0.0
        
        # Calculate grid win rate
        grid = summary.get('grid_trades', {})
        if grid.get('count', 0) > 0:
            summary['grid_win_rate'] = round(grid['wins'] / grid['count'] * 100, 2)
        else:
            summary['grid_win_rate'] = 0.0
        
        # Calculate TF win rate
        tf = summary.get('tf_trades', {})
        if tf.get('count', 0) > 0:
            summary['tf_win_rate'] = round(tf['wins'] / tf['count'] * 100, 2)
        else:
            summary['tf_win_rate'] = 0.0
        
        return summary
    
    def print_summary(self):
        """Print formatted summary to console"""
        summary = self.get_summary()
        
        print("\n" + "=" * 60)
        print("              LIVE TRADING SUMMARY")
        print("=" * 60)
        print(f"Total Trades:       {summary['total_trades']}")
        print(f"Wins:               {summary['wins']}")
        print(f"Losses:             {summary['losses']}")
        print(f"Breakeven:          {summary['breakeven']}")
        print(f"Win Rate:           {summary['win_rate']:.2f}%")
        print("-" * 60)
        print(f"Total Profit:       ${summary['total_profit_usd']:.2f}")
        print(f"Avg Profit/Trade:   ${summary['avg_profit_usd']:.2f}")
        print(f"Max Win:            ${summary['max_win_usd']:.2f}")
        print(f"Max Loss:           ${summary['max_loss_usd']:.2f}")
        print("-" * 60)
        print(f"Max Consecutive Wins:   {summary['max_consecutive_wins']}")
        print(f"Max Consecutive Losses: {summary['max_consecutive_losses']}")
        print("-" * 60)
        print(f"Grid Trades:        {summary['grid_trades']['count']} (WR: {summary['grid_win_rate']:.1f}%)")
        print(f"TF Trades:          {summary['tf_trades']['count']} (WR: {summary['tf_win_rate']:.1f}%)")
        print("=" * 60)
        print(f"First Trade: {summary.get('first_trade_date', 'N/A')}")
        print(f"Last Trade:  {summary.get('last_trade_date', 'N/A')}")
        print("=" * 60 + "\n")
    
    def get_recent_trades(self, count: int = 10) -> List[Dict]:
        """Get last N trades"""
        trades = []
        try:
            if os.path.exists(self.json_path):
                with open(self.json_path, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                    for line in lines[-count:]:
                        trades.append(json.loads(line.strip()))
        except Exception as e:
            logger.error(f"Failed to read recent trades: {e}")
        return trades
    
    def get_consecutive_losses(self, regime_filter: str = None) -> int:
        """
        Get current consecutive loss count
        
        regime_filter: Optional - only count losses in this regime (e.g., 'MILD_TREND')
        Returns: number of consecutive losses (0 if last trade was win or no trades)
        """
        if self.summary.get('current_streak_type') != 'LOSS':
            return 0
        
        # If no regime filter, return current streak count
        if not regime_filter:
            return self.summary.get('current_streak_count', 0)
        
        # With regime filter, count consecutive losses for that regime
        recent_trades = self.get_recent_trades(20)  # Check last 20 trades
        consecutive = 0
        for trade in reversed(recent_trades):
            if trade.get('regime') == regime_filter and trade.get('outcome') == 'LOSS':
                consecutive += 1
            elif trade.get('regime') == regime_filter:
                break  # Found a non-loss trade in this regime, stop counting
        
        return consecutive
    
    def get_daily_pnl(self) -> float:
        """
        Get total P/L for today only.
        Returns profit/loss in USD for trades closed TODAY (local time).
        Does NOT accumulate with previous days.
        """
        try:
            today_str = datetime.now().strftime('%Y-%m-%d')
            daily_pnl = 0.0
            
            if not os.path.exists(self.json_path):
                return 0.0
            
            # Scan ALL trades from file (read from end for efficiency)
            with open(self.json_path, 'r', encoding='utf-8') as f:
                for line in reversed(f.readlines()):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        trade = json.loads(line)
                        ts = trade.get('timestamp', '')
                        if ts.startswith(today_str):
                            daily_pnl += trade.get('profit_usd', 0.0)
                        elif ts < today_str:
                            # Past date reached, no need to scan further
                            break
                    except json.JSONDecodeError:
                        continue
            
            return round(daily_pnl, 2)
        except Exception as e:
            logger.warning(f"Error calculating daily PnL: {e}")
            return 0.0
    
    def should_pause_regime(self, regime: str, max_consecutive_losses: int = 3, 
                            pause_minutes: int = 20) -> tuple:
        """
        Check if trading should be paused for a specific regime due to consecutive losses
        
        Returns: (should_pause: bool, remaining_minutes: float, consecutive_losses: int)
        """
        consecutive = self.get_consecutive_losses(regime_filter=regime)
        
        if consecutive < max_consecutive_losses:
            return False, 0, consecutive
        
        # Check when last loss occurred
        recent_trades = self.get_recent_trades(5)
        if not recent_trades:
            return False, 0, consecutive
        
        # Find last loss in this regime
        last_loss_time = None
        for trade in reversed(recent_trades):
            if trade.get('regime') == regime and trade.get('outcome') == 'LOSS':
                last_loss_time = trade.get('timestamp')
                break
        
        if not last_loss_time:
            return False, 0, consecutive
        
        # Calculate time since last loss
        try:
            last_loss_dt = datetime.fromisoformat(last_loss_time)
            elapsed = (datetime.now() - last_loss_dt).total_seconds() / 60
            remaining = pause_minutes - elapsed
            
            if remaining > 0:
                return True, remaining, consecutive
            else:
                return False, 0, consecutive
        except Exception as e:
            logger.warning(f"Error checking pause time: {e}")
            return False, 0, consecutive


# Global instance for easy access
_trade_logger = None

def get_trade_logger() -> TradeHistoryLogger:
    """Get the global trade logger instance"""
    global _trade_logger
    if _trade_logger is None:
        _trade_logger = TradeHistoryLogger()
    return _trade_logger


def log_closed_position(position_info: Dict, profit_usd: float, exit_price: float, 
                        regime: str = None, session: str = None,
                        mfe_pips: float = None, mae_pips: float = None, 
                        price_after_close: float = None):
    """
    Convenience function to log a closed position from anywhere in the code
    
    position_info: dict with position details (ticket, symbol, type, volume, etc.)
    profit_usd: actual realized profit
    exit_price: price at which position was closed
    regime: Market regime at close (defaults to SIDEWAYS if None)
    session: Trading session at close (defaults to ASIA if None)
    mfe_pips: Maximum Favorable Excursion (max profit in pips before close)
    mae_pips: Maximum Adverse Excursion (max loss in pips during trade)
    price_after_close: Market price after position was closed
    """
    trade_logger = get_trade_logger()
    
    # Ensure regime and session are never None/UNKNOWN (for learning engine)
    if not regime or regime == 'UNKNOWN':
        regime = 'SIDEWAYS'  # Safe default
    if not session or session == 'UNKNOWN':
        session = 'ASIA'  # Safe default
    
    # In MT5: pos.ticket IS the position_id used in deal history
    # get_positions() returns 'identifier' (not 'position_id')
    pos_id = (position_info.get('position_id')
              or position_info.get('identifier')
              or position_info.get('ticket'))
    trade_info = {
        'ticket': position_info.get('ticket'),
        'position_id': pos_id,
        'symbol': position_info.get('symbol', 'XAUUSD'),
        'type': 'BUY' if position_info.get('type') == 0 else 'SELL',
        'volume': position_info.get('volume'),
        'entry_price': position_info.get('price_open'),
        'exit_price': exit_price,
        'sl': position_info.get('sl'),
        'tp': position_info.get('tp'),
        'profit_usd': profit_usd,
        'profit_pips': (exit_price - position_info.get('price_open', exit_price)) * 100 
                       if position_info.get('type') == 0 
                       else (position_info.get('price_open', exit_price) - exit_price) * 100,
        'comment': position_info.get('comment', ''),
        'magic': position_info.get('magic'),
        'open_time': position_info.get('time'),
        'close_time': datetime.now(),
        'regime': regime,
        'session': session,
        'mfe_pips': mfe_pips,
        'mae_pips': mae_pips,
        'price_after_close': price_after_close,
    }
    
    return trade_logger.log_trade(trade_info)


if __name__ == "__main__":
    # Test the logger
    logger = TradeHistoryLogger()
    
    # Log some test trades
    test_trade = {
        'ticket': 12345,
        'symbol': 'XAUUSD',
        'type': 'BUY',
        'volume': 0.01,
        'entry_price': 2650.50,
        'exit_price': 2651.30,
        'sl': 2649.00,
        'tp': 2652.00,
        'profit_usd': 8.00,
        'profit_pips': 80.0,
        'comment': 'GRID_BUY',
        'magic': 123456,
        'regime': 'SIDEWAYS',
        'session': 'London'
    }
    
    logger.log_trade(test_trade)
    
    # Print summary
    logger.print_summary()
