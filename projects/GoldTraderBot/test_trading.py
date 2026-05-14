"""
Test Trading Functionality
Script để test chức năng mua bán cơ bản trên MT5
"""

import MetaTrader5 as mt5
import time
from config import (
    MT5_LOGIN, MT5_PASSWORD, MT5_SERVER,
    SYMBOL, MAGIC_NUMBER
)

# ANSI colors for output
GREEN = '\033[32m'
RED = '\033[31m'
YELLOW = '\033[33m'
CYAN = '\033[36m'
RESET = '\033[0m'
BOLD = '\033[1m'

# Trading parameters
MIN_LOT_SIZE = 0.01
MAX_LOT_SIZE = 10.0
DEFAULT_SL_DISTANCE = 100  # points
DEFAULT_TP_DISTANCE = 200  # points
DEFAULT_RISK_USD = 10.0    # USD

def print_info(msg):
    print(f"{CYAN}{msg}{RESET}")

def print_success(msg):
    print(f"{GREEN}{BOLD}✓ {msg}{RESET}")

def print_error(msg):
    print(f"{RED}{BOLD}✗ {msg}{RESET}")

def print_warning(msg):
    print(f"{YELLOW}⚠ {msg}{RESET}")

def find_gold_symbol():
    """Tìm tên symbol chính xác cho Gold"""
    # Các tên symbol phổ biến cho vàng
    possible_names = ["XAUUSD", "XAUUSDm", "XAUUSD.a", "GOLD", "GOLDm"]
    
    print_info("\nTìm kiếm symbol Gold...")
    
    # Thử từng tên
    for name in possible_names:
        symbol_info = mt5.symbol_info(name)
        if symbol_info is not None:
            print_success(f"Tìm thấy: {name}")
            # Enable symbol nếu chưa được enable
            if not symbol_info.visible:
                if mt5.symbol_select(name, True):
                    print_info(f"  Đã enable symbol {name}")
            return name
    
    # Nếu không tìm thấy, list tất cả symbols có chứa XAU hoặc GOLD
    print_warning("Không tìm thấy symbol chuẩn. Tìm kiếm tất cả symbols...")
    all_symbols = mt5.symbols_get()
    gold_symbols = [s.name for s in all_symbols if 'XAU' in s.name.upper() or 'GOLD' in s.name.upper()]
    
    if gold_symbols:
        print_info(f"Tìm thấy {len(gold_symbols)} symbol(s) liên quan:")
        for sym in gold_symbols[:10]:  # Hiển thị tối đa 10
            print_info(f"  - {sym}")
        return gold_symbols[0]  # Trả về symbol đầu tiên
    
    print_error("Không tìm thấy symbol Gold nào!")
    return None

def initialize_mt5():
    """Khởi tạo kết nối MT5"""
    global SYMBOL  # Allow modifying global SYMBOL
    
    print_info("Đang kết nối MT5...")
    
    if not mt5.initialize():
        print_error(f"MT5 initialization failed: {mt5.last_error()}")
        return False
    
    # Đăng nhập
    authorized = mt5.login(MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER)
    
    if not authorized:
        print_error(f"Login failed: {mt5.last_error()}")
        mt5.shutdown()
        return False
    
    account_info = mt5.account_info()
    print_success(f"Kết nối thành công!")
    print_info(f"  Account: {account_info.login}")
    print_info(f"  Server: {account_info.server}")
    print_info(f"  Balance: ${account_info.balance:.2f}")
    print_info(f"  Equity: ${account_info.equity:.2f}")
    print_info(f"  Margin Free: ${account_info.margin_free:.2f}")
    
    # Kiểm tra Auto Trading
    terminal_info = mt5.terminal_info()
    if terminal_info is None:
        print_warning("Không thể lấy thông tin terminal")
    elif not terminal_info.trade_allowed:
        print_error("\n" + "="*60)
        print_error("AUTO TRADING CHƯA ĐƯỢC BẬT!")
        print_error("="*60)
        print_warning("Cách bật Auto Trading trong MT5:")
        print_warning("  1. Mở MT5 Terminal")
        print_warning("  2. Nhấn nút 'AutoTrading' trên toolbar (biểu tượng tín hiệu)")
        print_warning("  3. Hoặc nhấn tổ hợp phím: Ctrl + E")
        print_warning("  4. Kiểm tra góc trên bên phải có biểu tượng xanh")
        print_error("="*60 + "\n")
        mt5.shutdown()
        return False
    else:
        print_success("  Auto Trading: ENABLED ✓")
    
    # Tìm symbol chính xác
    detected_symbol = find_gold_symbol()
    if detected_symbol is None:
        print_error("Không thể tìm thấy symbol Gold!")
        mt5.shutdown()
        return False
    
    if detected_symbol != SYMBOL:
        print_warning(f"Symbol trong config ({SYMBOL}) khác với symbol thực tế ({detected_symbol})")
        SYMBOL = detected_symbol
        print_info(f"Đã chuyển sang sử dụng: {SYMBOL}")
    
    return True

def get_current_price():
    """Lấy giá hiện tại của symbol"""
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        print_error(f"Failed to get tick for {SYMBOL}")
        return None, None
    
    print_info(f"\nGiá hiện tại {SYMBOL}:")
    print_info(f"  Bid: {tick.bid:.2f}")
    print_info(f"  Ask: {tick.ask:.2f}")
    print_info(f"  Spread: {(tick.ask - tick.bid):.2f}")
    
    return tick.bid, tick.ask

def calculate_lot_size(risk_amount=None, sl_distance=None):
    """
    Tính lot size dựa trên risk amount
    
    Args:
        risk_amount: Số tiền risk (USD)
        sl_distance: Khoảng cách SL (points), nếu None sẽ dùng giá trị mặc định
    
    Returns:
        float: Lot size
    """
    if risk_amount is None:
        risk_amount = DEFAULT_RISK_USD
    if sl_distance is None:
        sl_distance = DEFAULT_SL_DISTANCE
    
    # Get symbol info
    symbol_info = mt5.symbol_info(SYMBOL)
    if symbol_info is None:
        print_error(f"Failed to get symbol info for {SYMBOL}")
        return MIN_LOT_SIZE
    
    # Calculate pip value
    # For gold, 1 point = $0.01 per standard lot (100 oz)
    pip_value = symbol_info.trade_tick_value
    
    # Calculate lot size
    lot_size = risk_amount / (sl_distance * pip_value)
    
    # Round to step
    lot_step = symbol_info.volume_step
    lot_size = round(lot_size / lot_step) * lot_step
    
    # Clamp to min/max
    lot_size = max(MIN_LOT_SIZE, min(lot_size, MAX_LOT_SIZE))
    
    print_info(f"\nLot Size Calculation:")
    print_info(f"  Risk Amount: ${risk_amount:.2f}")
    print_info(f"  SL Distance: {sl_distance} points")
    print_info(f"  Pip Value: ${pip_value:.2f}")
    print_info(f"  Calculated Lot: {lot_size:.2f}")
    
    return lot_size

def place_buy_order(lot_size=None, sl_distance=None, tp_distance=None, comment="Test BUY"):
    """
    Đặt lệnh BUY
    
    Args:
        lot_size: Lot size, nếu None sẽ tính tự động
        sl_distance: Khoảng cách SL (points)
        tp_distance: Khoảng cách TP (points)
        comment: Comment cho order
    
    Returns:
        OrderSendResult object hoặc None
    """
    # Get current price
    bid, ask = get_current_price()
    if bid is None:
        return None
    
    # Calculate lot size if not provided
    if lot_size is None:
        lot_size = calculate_lot_size()
    
    # Default distances
    if sl_distance is None:
        sl_distance = DEFAULT_SL_DISTANCE
    if tp_distance is None:
        tp_distance = DEFAULT_TP_DISTANCE
    
    # Calculate SL and TP
    sl = ask - sl_distance
    tp = ask + tp_distance
    
    # Prepare request
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": lot_size,
        "type": mt5.ORDER_TYPE_BUY,
        "price": ask,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    print_info(f"\nĐặt lệnh BUY:")
    print_info(f"  Symbol: {SYMBOL}")
    print_info(f"  Volume: {lot_size}")
    print_info(f"  Entry: {ask:.2f}")
    print_info(f"  SL: {sl:.2f} (-{sl_distance} points)")
    print_info(f"  TP: {tp:.2f} (+{tp_distance} points)")
    print_info(f"  Comment: {comment}")
    
    # Send order
    result = mt5.order_send(request)
    
    if result is None:
        print_error("order_send() returned None")
        return None
    
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        print_error(f"Order failed: {result.retcode} - {result.comment}")
        return None
    
    print_success(f"BUY order placed successfully!")
    print_info(f"  Order: #{result.order}")
    print_info(f"  Deal: #{result.deal}")
    print_info(f"  Price: {result.price:.2f}")
    
    return result

def place_sell_order(lot_size=None, sl_distance=None, tp_distance=None, comment="Test SELL"):
    """
    Đặt lệnh SELL
    
    Args:
        lot_size: Lot size, nếu None sẽ tính tự động
        sl_distance: Khoảng cách SL (points)
        tp_distance: Khoảng cách TP (points)
        comment: Comment cho order
    
    Returns:
        OrderSendResult object hoặc None
    """
    # Get current price
    bid, ask = get_current_price()
    if bid is None:
        return None
    
    # Calculate lot size if not provided
    if lot_size is None:
        lot_size = calculate_lot_size()
    
    # Default distances
    if sl_distance is None:
        sl_distance = DEFAULT_SL_DISTANCE
    if tp_distance is None:
        tp_distance = DEFAULT_TP_DISTANCE
    
    # Calculate SL and TP
    sl = bid + sl_distance
    tp = bid - tp_distance
    
    # Prepare request
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": lot_size,
        "type": mt5.ORDER_TYPE_SELL,
        "price": bid,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    print_info(f"\nĐặt lệnh SELL:")
    print_info(f"  Symbol: {SYMBOL}")
    print_info(f"  Volume: {lot_size}")
    print_info(f"  Entry: {bid:.2f}")
    print_info(f"  SL: {sl:.2f} (+{sl_distance} points)")
    print_info(f"  TP: {tp:.2f} (-{tp_distance} points)")
    print_info(f"  Comment: {comment}")
    
    # Send order
    result = mt5.order_send(request)
    
    if result is None:
        print_error("order_send() returned None")
        return None
    
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        print_error(f"Order failed: {result.retcode} - {result.comment}")
        return None
    
    print_success(f"SELL order placed successfully!")
    print_info(f"  Order: #{result.order}")
    print_info(f"  Deal: #{result.deal}")
    print_info(f"  Price: {result.price:.2f}")
    
    return result

def get_open_positions():
    """Lấy danh sách positions đang mở"""
    positions = mt5.positions_get(symbol=SYMBOL)
    
    if positions is None:
        print_error(f"Failed to get positions: {mt5.last_error()}")
        return []
    
    if len(positions) == 0:
        print_info("\nKhông có position nào đang mở")
        return []
    
    print_info(f"\nCó {len(positions)} position(s) đang mở:")
    for pos in positions:
        direction = "BUY" if pos.type == mt5.ORDER_TYPE_BUY else "SELL"
        profit_color = GREEN if pos.profit >= 0 else RED
        print_info(f"  #{pos.ticket} {direction} {pos.volume} @ {pos.price_open:.2f}")
        print(f"    SL: {pos.sl:.2f} | TP: {pos.tp:.2f} | Profit: {profit_color}{pos.profit:.2f}{RESET}")
        print(f"    Comment: {pos.comment}")
    
    return list(positions)

def close_position(ticket, comment="Test Close"):
    """
    Đóng position theo ticket
    
    Args:
        ticket: Ticket number của position
        comment: Comment cho lệnh đóng
    
    Returns:
        OrderSendResult object hoặc None
    """
    # Get position
    positions = mt5.positions_get(ticket=ticket)
    
    if positions is None or len(positions) == 0:
        print_error(f"Position #{ticket} not found")
        return None
    
    position = positions[0]
    
    # Determine close type
    if position.type == mt5.ORDER_TYPE_BUY:
        close_type = mt5.ORDER_TYPE_SELL
        close_price = mt5.symbol_info_tick(SYMBOL).bid
    else:
        close_type = mt5.ORDER_TYPE_BUY
        close_price = mt5.symbol_info_tick(SYMBOL).ask
    
    # Prepare request
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": position.volume,
        "type": close_type,
        "position": ticket,
        "price": close_price,
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    print_info(f"\nĐóng position #{ticket}:")
    print_info(f"  Type: {'BUY' if position.type == mt5.ORDER_TYPE_BUY else 'SELL'}")
    print_info(f"  Volume: {position.volume}")
    print_info(f"  Open Price: {position.price_open:.2f}")
    print_info(f"  Close Price: {close_price:.2f}")
    print_info(f"  Current Profit: {position.profit:.2f}")
    
    # Send close order
    result = mt5.order_send(request)
    
    if result is None:
        print_error("order_send() returned None")
        return None
    
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        print_error(f"Close failed: {result.retcode} - {result.comment}")
        return None
    
    print_success(f"Position #{ticket} closed successfully!")
    print_info(f"  Deal: #{result.deal}")
    print_info(f"  Price: {result.price:.2f}")
    
    return result

def close_all_positions(comment="Close All"):
    """Đóng tất cả positions của SYMBOL"""
    positions = get_open_positions()
    
    if len(positions) == 0:
        return
    
    print_info(f"\nĐóng tất cả {len(positions)} position(s)...")
    
    for pos in positions:
        close_position(pos.ticket, comment=comment)
        time.sleep(0.5)  # Delay nhỏ giữa các lệnh

def test_menu():
    """Menu test tương tác"""
    while True:
        print("\n" + "="*50)
        print(f"{BOLD}{CYAN}TEST TRADING MENU{RESET}")
        print("="*50)
        print("1. Kiểm tra giá hiện tại")
        print("2. Xem positions đang mở")
        print("3. Đặt lệnh BUY")
        print("4. Đặt lệnh SELL")
        print("5. Đóng position (theo ticket)")
        print("6. Đóng tất cả positions")
        print("7. Test nhanh (BUY -> chờ -> Close)")
        print("0. Thoát")
        print("="*50)
        
        choice = input(f"{YELLOW}Chọn: {RESET}").strip()
        
        if choice == '1':
            get_current_price()
            
        elif choice == '2':
            get_open_positions()
            
        elif choice == '3':
            lot = input("Lot size (Enter = auto): ").strip()
            lot = float(lot) if lot else None
            place_buy_order(lot_size=lot)
            
        elif choice == '4':
            lot = input("Lot size (Enter = auto): ").strip()
            lot = float(lot) if lot else None
            place_sell_order(lot_size=lot)
            
        elif choice == '5':
            get_open_positions()
            ticket = input("Ticket number: ").strip()
            if ticket:
                close_position(int(ticket))
                
        elif choice == '6':
            confirm = input(f"{RED}Xác nhận đóng tất cả? (yes/no): {RESET}").strip().lower()
            if confirm == 'yes':
                close_all_positions()
                
        elif choice == '7':
            print_info("\nTest nhanh: Đặt BUY -> Chờ 10s -> Đóng")
            result = place_buy_order(comment="Quick Test")
            if result:
                print_info("Chờ 10 giây...")
                time.sleep(10)
                close_position(result.order)
                
        elif choice == '0':
            print_info("Thoát...")
            break
            
        else:
            print_warning("Lựa chọn không hợp lệ!")

def main():
    """Main function"""
    print(f"\n{BOLD}{CYAN}{'='*50}")
    print("  TEST TRADING FUNCTIONALITY")
    print(f"{'='*50}{RESET}\n")
    
    # Initialize MT5
    if not initialize_mt5():
        return
    
    try:
        # Run interactive menu
        test_menu()
        
    except KeyboardInterrupt:
        print_info("\n\nNgắt bởi người dùng")
        
    except Exception as e:
        print_error(f"Error: {e}")
        import traceback
        traceback.print_exc()
        
    finally:
        # Shutdown MT5
        print_info("\nĐóng kết nối MT5...")
        mt5.shutdown()
        print_success("Done!")

if __name__ == "__main__":
    main()
