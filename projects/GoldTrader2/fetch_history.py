"""
Tool tải dữ liệu lịch sử từ MT5 (Real Data Downloader)
Download data directly from MetaTrader 5 and save to CSV
Hỗ trợ tải dữ liệu xa hơn bằng cách chia nhỏ và ghép lại
"""

import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timedelta
import pytz
import os
import config
import time

def check_symbol_exists(symbol):
    """
    Kiểm tra symbol có tồn tại trong MT5 không và tìm các symbol tương tự
    """
    # Lấy tất cả symbols
    symbols = mt5.symbols_get()
    if symbols is None:
        return None, []
    
    symbol_names = [s.name for s in symbols]
    
    # Kiểm tra symbol có tồn tại không
    if symbol in symbol_names:
        return True, []
    
    # Tìm các symbol tương tự (chứa XAU hoặc GOLD)
    similar = [s for s in symbol_names if 'XAU' in s.upper() or 'GOLD' in s.upper()]
    return False, similar

def download_data(symbol="XAUUSDm", timeframe="M1", days=90, output_file=None, chunk_days=10):
    """
    Tải dữ liệu từ MT5 theo từng phần rồi ghép lại (để lấy dữ liệu xa hơn)
    symbol: Cặp tiền (XAUUSD)
    timeframe: Khung thời gian (M1, M5, H1, H4, D1)
    days: Tổng số ngày lùi về quá khứ để tải
    output_file: Đường dẫn file lưu (nếu None sẽ tự tạo trong folder data)
    chunk_days: Số ngày tải mỗi phần (mặc định 10 ngày/chunk để tránh giới hạn MT5)
    """
    print("="*50)
    print(f"MT5 DATA DOWNLOADER - {symbol} {timeframe}")
    print(f"Tải {days} ngày dữ liệu (chia thành các phần {chunk_days} ngày)")
    print("="*50)

    # 1. Kết nối MT5
    if not mt5.initialize():
        print(f"[ERROR] Ket noi MT5 that bai. Loi: {mt5.last_error()}")
        print("💡 Hãy chắc chắn bác đã bật phần mềm MT5 lên rồi nhé!")
        return False

    # Login (nếu cần, cấu hình trong config.py)
    if config.MT5_LOGIN and config.MT5_PASSWORD:
        login_result = mt5.login(config.MT5_LOGIN, password=config.MT5_PASSWORD, server=config.MT5_SERVER)
        if login_result:
            print(f"[OK] Da dang nhap MT5: Account {config.MT5_LOGIN}")
        else:
            print(f"[WARN] Khong dang nhap duoc MT5 (se thu tiep): {mt5.last_error()}")
    
    # Kiểm tra symbol có tồn tại không
    print(f"\n🔍 Đang kiểm tra symbol '{symbol}'...")
    exists, similar = check_symbol_exists(symbol)
    
    if exists is None:
        print("[ERROR] Khong lay duoc danh sach symbols tu MT5")
        mt5.shutdown()
        return False
    
    if not exists:
        print(f"[ERROR] Symbol '{symbol}' khong ton tai trong MT5!")
        if similar:
            print(f"\n💡 Có {len(similar)} symbol vàng tương tự:")
            for s in similar[:10]:  # Hiển thị tối đa 10
                print(f"   - {s}")
            print(f"\n[WARN] Hay sua SYMBOL trong file thanh mot trong cac symbol tren!")
        mt5.shutdown()
        return False
    
    print(f"[OK] Symbol '{symbol}' hop le!")
    
    # Kiểm tra symbol có được select không
    if not mt5.symbol_select(symbol, True):
        print(f"[WARN] Khong the select symbol '{symbol}'. Thu them vao Market Watch...")
        mt5.shutdown()
        return False

    # 2. Map timeframe string sang MT5 constant
    tf_map = {
        "M1": mt5.TIMEFRAME_M1,
        "M5": mt5.TIMEFRAME_M5,
        "M15": mt5.TIMEFRAME_M15,
        "M30": mt5.TIMEFRAME_M30,
        "H1": mt5.TIMEFRAME_H1,
        "H4": mt5.TIMEFRAME_H4,
        "D1": mt5.TIMEFRAME_D1,
    }
    
    if timeframe not in tf_map:
        print(f"[ERROR] Timeframe khong hop le: {timeframe}")
        mt5.shutdown()
        return False
        
    mt5_tf = tf_map[timeframe]

    # 3. Tính số nến mỗi ngày theo timeframe
    candles_per_day_map = {
        "M1": 1440,
        "M5": 288,
        "M15": 96,
        "M30": 48,
        "H1": 24,
        "H4": 6,
        "D1": 1,
    }
    candles_per_day = candles_per_day_map.get(timeframe, 1440)
    
    # 4. Tính số chunks cần tải
    timezone = pytz.timezone("Etc/UTC")
    utc_now = datetime.now(timezone)
    
    num_chunks = (days + chunk_days - 1) // chunk_days  # Làm tròn lên
    all_dataframes = []
    
    print(f"[INFO] Se tai {num_chunks} phan, moi phan ~{chunk_days} ngay")
    print("")
    
    # 5. Tải từng chunk
    for i in range(num_chunks):
        chunk_start_day = i * chunk_days
        chunk_end_day = min((i + 1) * chunk_days, days)
        actual_chunk_days = chunk_end_day - chunk_start_day
        
        # Tính thời điểm bắt đầu và kết thúc cho chunk này
        utc_to = utc_now - timedelta(days=chunk_start_day)
        utc_from = utc_now - timedelta(days=chunk_end_day)
        
        count = actual_chunk_days * candles_per_day
        
        print(f"🔄 Chunk {i+1}/{num_chunks}: Tải {count} nến từ {utc_from.strftime('%Y-%m-%d')} đến {utc_to.strftime('%Y-%m-%d')}...")
        
        # Tải dữ liệu cho chunk này
        rates = mt5.copy_rates_range(symbol, mt5_tf, utc_from, utc_to)
        
        if rates is None or len(rates) == 0:
            print(f"[WARN] Chunk {i+1} khong co du lieu, bo qua...")
            continue
        
        # Chuyển sang DataFrame
        df_chunk = pd.DataFrame(rates)
        df_chunk['time'] = pd.to_datetime(df_chunk['time'], unit='s')
        
        all_dataframes.append(df_chunk)
        print(f"[OK] Chunk {i+1}: Da tai {len(df_chunk)} dong")
        
        # Delay ngắn giữa các request để tránh quá tải
        if i < num_chunks - 1:
            time.sleep(0.5)
    
    mt5.shutdown()

    # 6. Kiểm tra có dữ liệu không
    if len(all_dataframes) == 0:
        print("[ERROR] Khong tai duoc du lieu. Co the do:")
        print(f"   - Symbol '{symbol}' sai hoặc chưa có trong Market Watch")
        print("   - Chưa có dữ liệu lịch sử (Bác mở chart cuộn về quá khứ để MT5 tải về cache)")
        return False

    # 7. Ghép tất cả các chunk lại
    print("\n🔗 Đang ghép các phần lại với nhau...")
    df = pd.concat(all_dataframes, ignore_index=True)
    
    # Loại bỏ duplicates (nếu có) dựa trên timestamp
    df = df.drop_duplicates(subset=['time'], keep='first')
    
    # Sắp xếp theo thời gian
    df = df.sort_values('time').reset_index(drop=True)
    
    print(f"[OK] Tong cong da tai {len(df)} dong du lieu sau khi ghep!")

    # 8. Format DataFrame
    df = df.rename(columns={
        'time': 'timestamp',
        'tick_volume': 'volume'
    })
    
    # Chọn cột cần thiết
    df = df[['timestamp', 'open', 'high', 'low', 'close', 'volume']]
    
    # 9. Lưu file CSV
    if output_file is None:
        if not os.path.exists('data'):
            os.makedirs('data')
        output_file = f"data/{symbol}_{timeframe}.csv"
    
    df.to_csv(output_file, index=False)
    print(f"💾 Dữ liệu đã lưu tại: {output_file}")
    
    # Preview
    print("\n📅 Xem trước 5 dòng đầu (dữ liệu cũ nhất):")
    print(df.head())
    print("-" * 50)
    print("📅 Xem trước 5 dòng cuối (dữ liệu mới nhất):")
    print(df.tail())
    
    # Thống kê
    print("\n[STATS] THONG KE:")
    print(f"   - Từ ngày: {df['timestamp'].min()}")
    print(f"   - Đến ngày: {df['timestamp'].max()}")
    print(f"   - Tổng số dòng: {len(df)}")
    
    return True


if __name__ == "__main__":
    # CẤU HÌNH TẢI Ở ĐÂY
    SYMBOL = config.SYMBOL  # Lấy từ config.py (XAUUSDm)
    TIMEFRAME = "M1"
    DAYS_TO_DOWNLOAD = 180  # Tải 3 tháng dữ liệu M1
    CHUNK_DAYS = 10  # Mỗi lần tải 10 ngày (có thể tăng lên nếu muốn)
    
    print("⚙️ CẤU HÌNH:")
    print(f"   Symbol: {SYMBOL}")
    print(f"   Timeframe: {TIMEFRAME}")
    print(f"   Tổng số ngày: {DAYS_TO_DOWNLOAD}")
    print(f"   Chunk size: {CHUNK_DAYS} ngày/lần")
    print("")
    
    success = download_data(SYMBOL, TIMEFRAME, DAYS_TO_DOWNLOAD, chunk_days=CHUNK_DAYS)
    
    if success:
        print("\n🎉 XONG! Bây giờ bác có thể chạy Bot Backtest:")
        print(f"   python main.py --mode backtest --train-ml")


