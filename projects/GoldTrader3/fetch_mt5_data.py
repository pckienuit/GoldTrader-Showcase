import sys
import argparse
import pandas as pd
from loguru import logger
from core.mt5_connector import MT5Connector

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--symbol', type=str, default='XAUUSD')
    parser.add_argument('--timeframe', type=str, default='M5')
    parser.add_argument('--bars', type=int, default=10000)
    parser.add_argument('--out', type=str, default='xauusd_m5.csv')
    args = parser.parse_args()

    connector = MT5Connector()
    connector.symbol = args.symbol
    
    if not connector.connect():
        print('Lỗi: Lỗi kết nối MT5. Hãy chắc chắn MT5 đã mở.')
        sys.exit(1)
        
    print(f'Đang lấy {args.bars} nến {args.timeframe} của {args.symbol}...')
    df = connector.get_market_data(args.timeframe, num_bars=args.bars)
    
    if df is not None and not df.empty:
        df.to_csv(args.out, index=False)
        print(f'Thành công! Đã lưu {len(df)} nến vào file {args.out}')
        print(f'Từ: {df['time'].iloc[0]} -> Đến: {df['time'].iloc[-1]}')
    else:
        print('Không có dữ liệu trả về từ MT5.')
        
    connector.disconnect()

if __name__ == '__main__':
    main()
