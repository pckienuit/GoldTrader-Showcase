"""
Trade History Logger
Ghi lại toàn bộ lịch sử giao dịch vào file CSV
"""

import csv
import os
from datetime import datetime
from threading import Lock

class TradeLogger:
    """Logger chuyên dụng cho lịch sử giao dịch"""
    
    def __init__(self, log_dir="trade_history"):
        """
        Khởi tạo Trade Logger
        
        Args:
            log_dir: Thư mục chứa file log
        """
        self.log_dir = log_dir
        self.lock = Lock()
        
        # Tạo thư mục nếu chưa có
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)
        
        # File log theo tháng
        current_month = datetime.now().strftime("%Y%m")
        self.log_file = os.path.join(log_dir, f"trades_{current_month}.csv")
        
        # Khởi tạo file nếu chưa tồn tại
        self._init_log_file()
    
    def _init_log_file(self):
        """Tạo file CSV với header nếu chưa tồn tại"""
        if not os.path.exists(self.log_file):
            with open(self.log_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'Timestamp',
                    'Symbol',
                    'Magic',
                    'Type',
                    'Action',
                    'Ticket',
                    'Entry_Price',
                    'SL',
                    'TP',
                    'Lot',
                    'Exit_Price',
                    'Profit_USD',
                    'Duration_Minutes',
                    'Signal',
                    'Status',
                    'Comment'
                ])
    
    def log_order_open(self, symbol, magic, order_type, ticket, entry_price, sl, tp, lot, signal, comment=""):
        """
        Ghi log khi mở lệnh
        
        Args:
            symbol: Symbol (e.g., XAUUSD)
            magic: Magic number
            order_type: BUY/SELL
            ticket: Order ticket number
            entry_price: Giá vào lệnh
            sl: Stop Loss
            tp: Take Profit
            lot: Lot size
            signal: Tín hiệu (e.g., "Bullish Engulfing", "Grid BUY L1")
            comment: Ghi chú thêm
        """
        with self.lock:
            with open(self.log_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    symbol,
                    magic,
                    order_type,
                    'OPEN',
                    ticket,
                    f"{entry_price:.2f}",
                    f"{sl:.2f}",
                    f"{tp:.2f}",
                    f"{lot:.2f}",
                    '',  # Exit price (chưa có)
                    '',  # Profit (chưa có)
                    '',  # Duration (chưa có)
                    signal,
                    'PENDING',
                    comment
                ])
    
    def log_order_close(self, symbol, magic, order_type, ticket, entry_price, exit_price, profit, duration_minutes, signal, status, comment=""):
        """
        Ghi log khi đóng lệnh
        
        Args:
            symbol: Symbol
            magic: Magic number
            order_type: BUY/SELL
            ticket: Order ticket number
            entry_price: Giá vào lệnh
            exit_price: Giá đóng lệnh
            profit: Lời/lỗ (USD)
            duration_minutes: Thời gian giữ lệnh (phút)
            signal: Tín hiệu ban đầu
            status: WIN/LOSS/BREAKEVEN
            comment: Ghi chú thêm
        """
        with self.lock:
            with open(self.log_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    symbol,
                    magic,
                    order_type,
                    'CLOSE',
                    ticket,
                    f"{entry_price:.2f}",
                    '',  # SL (không cần khi đóng)
                    '',  # TP (không cần khi đóng)
                    '',  # Lot (không cần khi đóng)
                    f"{exit_price:.2f}",
                    f"{profit:.2f}",
                    f"{duration_minutes:.0f}",
                    signal,
                    status,
                    comment
                ])
    
    def log_grid_status(self, symbol, num_positions, num_pending, total_profit, comment=""):
        """
        Ghi log trạng thái Grid Trading
        
        Args:
            symbol: Symbol
            num_positions: Số positions đang mở
            num_pending: Số lệnh chờ
            total_profit: Tổng P/L
            comment: Ghi chú
        """
        with self.lock:
            with open(self.log_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    symbol,
                    '',  # Magic
                    'GRID',
                    'STATUS',
                    '',  # Ticket
                    '',  # Entry
                    '',  # SL
                    '',  # TP
                    '',  # Lot
                    '',  # Exit
                    f"{total_profit:.2f}",
                    '',  # Duration
                    f"Positions:{num_positions}, Pending:{num_pending}",
                    '',
                    comment
                ])
    
    def get_monthly_stats(self):
        """
        Lấy thống kê giao dịch trong tháng
        
        Returns:
            dict: Thống kê {total_trades, wins, losses, total_profit, win_rate}
        """
        if not os.path.exists(self.log_file):
            return {
                'total_trades': 0,
                'wins': 0,
                'losses': 0,
                'total_profit': 0.0,
                'win_rate': 0.0
            }
        
        total_trades = 0
        wins = 0
        losses = 0
        total_profit = 0.0
        
        with open(self.log_file, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if row['Action'] == 'CLOSE' and row['Status'] in ['WIN', 'LOSS']:
                    total_trades += 1
                    profit = float(row['Profit_USD']) if row['Profit_USD'] else 0.0
                    total_profit += profit
                    
                    if profit > 0:
                        wins += 1
                    elif profit < 0:
                        losses += 1
        
        win_rate = (wins / total_trades * 100) if total_trades > 0 else 0.0
        
        return {
            'total_trades': total_trades,
            'wins': wins,
            'losses': losses,
            'total_profit': total_profit,
            'win_rate': win_rate
        }


# Singleton instance
_trade_logger = None

def get_trade_logger():
    """Lấy singleton instance của TradeLogger"""
    global _trade_logger
    if _trade_logger is None:
        _trade_logger = TradeLogger()
    return _trade_logger
