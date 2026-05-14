# =============================================================================
# XAUUSD M5 Trading Bot - Configuration
# =============================================================================

import MetaTrader5 as mt5

# -----------------------------------------------------------------------------
# Thông tin tài khoản MT5
# Thay đổi các giá trị này theo tài khoản của bạn
# -----------------------------------------------------------------------------
MT5_LOGIN = 12345678        # Số tài khoản MT5
MT5_PASSWORD = "your_password"  # Mật khẩu
MT5_SERVER = "Broker-Server"  # Server (ví dụ: Exness-MT5Trial, Exness-MT5Real)

# -----------------------------------------------------------------------------
# Cấu hình giao dịch
# -----------------------------------------------------------------------------
SYMBOL = "XAUUSD"              # Cặp tiền tệ giao dịch
TIMEFRAME = mt5.TIMEFRAME_M5   # Khung thời gian M1
RISK_USD = 20                  # Số tiền rủi ro cố định mỗi lệnh (USD)
MAGIC_NUMBER = 234000          # Magic number để nhận diện lệnh của bot

# -----------------------------------------------------------------------------
# Cấu hình chỉ báo kỹ thuật
# -----------------------------------------------------------------------------
EMA_PERIOD = 200               # Chu kỳ EMA cho bộ lọc xu hướng
RSI_PERIOD = 14                # Chu kỳ RSI
RSI_MIN = 40                   # Ngưỡng RSI tối thiểu
RSI_MAX = 60                   # Ngưỡng RSI tối đa

# -----------------------------------------------------------------------------
# Cấu hình nhận diện Sideway (ADX)
# -----------------------------------------------------------------------------
ADX_PERIOD = 14                # Chu kỳ ADX
ADX_THRESHOLD = 30             # Ngưỡng ADX tối thiểu (siết chặt > 30 để lọc trend chất lượng)

# -----------------------------------------------------------------------------
# Quản trị rủi ro động (Dynamic Risk Management)
# -----------------------------------------------------------------------------
RISK_NORMAL = 40               # Số tiền rủi ro bình thường (USD)
RISK_REDUCED = 20              # Số tiền rủi ro giảm sau khi thua (USD)
USE_DYNAMIC_RISK = True        # Bật/tắt quản trị rủi ro động

RR_RATIO = 2                   # Tỷ lệ Risk:Reward (TP = RR_RATIO * SL distance)
DEVIATION = 20                 # Độ trượt giá cho phép (points)

# -----------------------------------------------------------------------------
# Cấu hình vòng lặp
# -----------------------------------------------------------------------------
CHECK_INTERVAL_SECONDS = 5     # Kiểm tra M5 mỗi 5 giây
M1_CHECK_INTERVAL_SECONDS = 1  # Kiểm tra M1 Grid mỗi 1 giây (phản ứng nhanh với giá vàng)

# =============================================================================
# ADVANCED BACKTEST FEATURES
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Lãi kép (Compounding) - Risk dựa trên % số dư
# -----------------------------------------------------------------------------
USE_COMPOUNDING = True          # Bật/tắt lãi kép
RISK_PERCENT = 1.5              # Giảm risk M5 xuống 1.5% để làm mượt Equity
INITIAL_BALANCE = 2000          # Số dư ban đầu cho backtest (USD)

# De-leveraging: Giảm risk khi balance tăng cao để bảo vệ lợi nhuận
USE_DELEVERAGE = True           # Bật/tắt de-leveraging
DELEVERAGE_THRESHOLDS = [
    (8000, 0.5),    # Balance > $8000 → Risk = 0.5%
    (5000, 1.0),    # Balance > $5000 → Risk = 1.0%
    (0, 2.0),       # Balance <= $5000 → Risk = 2.0% (default)
]

# -----------------------------------------------------------------------------
# 2. Multi-Symbol Trading - Quét nhiều tài sản
# -----------------------------------------------------------------------------
USE_MULTI_SYMBOL = True         # Bật/tắt đa tài sản
SYMBOLS_TO_TRADE = [
    "XAUUSDm",   # Vàng (Tập trung tối đa cho Vàng)
    # "EURUSDm", # Tạm ngưng EURUSDm để tối ưu nguồn lực
]

# -----------------------------------------------------------------------------
# 3. Session Filtering - Lọc theo phiên giao dịch (giờ VN = UTC+7)
# -----------------------------------------------------------------------------
USE_SESSION_FILTER = True       # Bật/tắt lọc phiên
PEAK_HOURS_START = 14           # Giờ bắt đầu phiên cao điểm (14:00 VN = London open)
PEAK_HOURS_END = 23             # Giờ kết thúc phiên cao điểm (23:00 VN = NY close)
PEAK_RISK_MULTIPLIER = 1.25     # Nhân risk x1.25 vào giờ cao điểm

# OFF-PEAK optimization: Chọn 1 trong 2 mode
SKIP_OFF_PEAK = True            # True = Không giao dịch vào giờ thấp điểm (khuyến nghị)
OFF_PEAK_RISK_MULTIPLIER = 0.25 # Nếu SKIP_OFF_PEAK=False, dùng risk x0.25 (cực thấp)

# -----------------------------------------------------------------------------
# 4. Pyramiding - Nhồi lệnh khi đang thắng
# -----------------------------------------------------------------------------
USE_PYRAMIDING = True           # Bật/tắt pyramiding
MAX_PYRAMID_POSITIONS = 2       # Số lệnh tối đa cùng hướng (bao gồm lệnh gốc)
PYRAMID_TRIGGER_RATIO = 0.5     # Kích hoạt khi giá đi được 50% về TP
PYRAMID_LOT_RATIO = 0.5         # Lot của lệnh pyramid = 50% lot gốc

# -----------------------------------------------------------------------------
# 4.1 Trailing Stop - Dời SL theo giá khi có lời
# -----------------------------------------------------------------------------
USE_TRAILING_STOP = True        # Bật/tắt trailing stop
TRAILING_ACTIVATION_PIPS = 15   # Kích hoạt trailing khi lời >= 15 pips (phản ứng nhanh hơn)
TRAILING_DISTANCE_PIPS = 10     # Khoảng cách SL cách giá hiện tại 10 pips
TRAILING_STEP_PIPS = 2          # Dời SL khi giá di chuyển >= 2 pips (phản ứng nhanh hơn)
# Ví dụ: BUY @ 2700, TP @ 2750
#   - Giá lên 2715 (lời 15 pips): SL dời từ 2680 → 2705 (cách giá 10 pips)
#   - Giá lên 2717 (thêm 2 pips): SL dời → 2707
#   - Giá lên 2720: SL dời → 2710
#   → Giá quay về 2710: Chốt lời +10 pips (thay vì SL -20 pips ban đầu)

# =============================================================================
# 5. DYNAMIC ADX SYSTEM
# =============================================================================

# -----------------------------------------------------------------------------
# 5.1 Multi-Timeframe ADX - Xác nhận xu hướng từ nhiều khung thời gian
# -----------------------------------------------------------------------------
USE_MTF_ADX = True              # Bật/tắt multi-timeframe ADX
MTF_TIMEFRAMES = [
    # (timeframe, weight) - Weight cao = quan trọng hơn
    ("M5", 1.0),                # Khung chính
    ("M15", 1.5),               # Xác nhận xu hướng ngắn hạn
    ("H1", 2.0),                # Xác nhận xu hướng trung hạn
]
MTF_MIN_CONFIRMS = 2            # Số khung thời gian tối thiểu phải confirm (ADX > threshold)

# -----------------------------------------------------------------------------
# 5.2 Adaptive ADX Threshold - Điều chỉnh threshold theo volatility
# -----------------------------------------------------------------------------
USE_ADAPTIVE_ADX = True         # Bật/tắt adaptive ADX
ADAPTIVE_ADX_LOOKBACK = 50      # Số nến để tính volatility trung bình
ADAPTIVE_ADX_BASE = 23          # ADX threshold cơ bản
ADAPTIVE_ADX_VOLATILITY_MULT = 0.2  # Nhân volatility với hệ số này để điều chỉnh threshold
# Công thức: threshold = base + (current_volatility / avg_volatility - 1) * base * mult

# -----------------------------------------------------------------------------
# 5.3 ADX Optimizer - Tự động tìm threshold tối ưu
# -----------------------------------------------------------------------------
USE_OPTIMIZED_ADX = True        # Bật/tắt sử dụng ADX từ optimizer
OPTIMAL_ADX_FILE = "optimal_adx.json"  # File lưu kết quả tối ưu
OPTIMIZER_LOOKBACK_DAYS = 60    # Số ngày dữ liệu để tối ưu
OPTIMIZER_ADX_RANGE = (18, 30)  # ADX range để test (min, max)
OPTIMIZER_ADX_STEP = 1          # Bước nhảy khi test ADX

# =============================================================================
# 6. DUAL-BOT SYSTEM - M1 SCALPING
# =============================================================================

# -----------------------------------------------------------------------------
# 6.1 Dual-Bot Mode - Tự động chuyển đổi giữa M5 Trend và M1 Scalping
# -----------------------------------------------------------------------------
USE_DUAL_BOT = True             # Bật/tắt chế độ Bot kép
# Tăng Risk M1 lên bằng M5 (vì PF Grid rất cao)
M1_RISK_MULTIPLIER = 1.0        # Risk của M1 = 100% risk của M5 (đã tối ưu)

# -----------------------------------------------------------------------------
# 6.2 ADX Thông Minh - Adaptive Threshold + Slope Detection
# -----------------------------------------------------------------------------
# Thay vì dùng ADX > 25 cố định, dùng ADX > EMA(ADX, period)
USE_ADAPTIVE_ADX_THRESHOLD = True
ADX_EMA_PERIOD = 50             # Chu kỳ EMA cho ngưỡng ADX thích nghi

# ADX Slope Detection - Xác định xu hướng đang mạnh lên hay yếu đi
USE_ADX_SLOPE = True            # Bật/tắt logic Slope
ADX_SLOPE_PERIOD = 5            # Số nến để tính slope (độ dốc ADX)

# Chế độ Tấn công (M5 Trend): ADX > EMA(ADX) VÀ Slope > 0
# Chế độ Phòng thủ (M1 Sideway): ADX < EMA(ADX) HOẶC Slope < 0

# Fallback threshold khi không dùng adaptive
SIDEWAY_ADX_THRESHOLD = 20      # ADX < 20 = sideway (fallback)
SIDEWAY_MIN_CANDLES = 10        # Số nến tối thiểu để xác nhận sideway

# -----------------------------------------------------------------------------
# 6.3 Session Trading Windows (Giờ VN = GMT+7)
# -----------------------------------------------------------------------------
# 
# ⏱️ KHUNG GIỜ GIAO DỊCH TỐI ƯU:
# 
# | Phiên      | Giờ VN         | Hoạt động          |
# |------------|----------------|-------------------|
# | Sydney     | 05:00 - 14:00  | M1 Mean Reversion (EURUSD sideway mượt) |
# | Tokyo      | 07:00 - 16:00  | M1 Mean Reversion (thanh khoản tăng)    |
# | London     | 14:00 - 23:00  | M5 Trend Following (ADX tăng mạnh)      |
# | Bank Reset | 04:00 - 06:00  | ⛔ NGHỈ (Spread giãn rộng)              |
#
# -----------------------------------------------------------------------------

# M1 Scalping Session (Giờ "ngủ đông" của EURUSD)
ASIAN_SESSION_START = 6         # 06:00 giờ VN (sau khi Spread ổn định)
ASIAN_SESSION_END = 14          # 14:00 giờ VN (trước khi London mở cửa)
USE_ASIAN_SESSION_FILTER = True # Chỉ scalp M1 trong vùng sideway này

# Bank Session Transition Blackout (Spread giãn rộng)
BLACKOUT_START = 4              # 04:00 giờ VN 
BLACKOUT_END = 6                # 06:00 giờ VN
USE_BLACKOUT_FILTER = True      # Bật/tắt bộ lọc nghỉ giao phiên

# -----------------------------------------------------------------------------
# 6.4 XAUUSD - Grid Trading Strategy (M1)
# -----------------------------------------------------------------------------
# Chiến lược: Đặt lưới lệnh chờ (pending orders) mua/bán cách đều nhau
# 
# ⚠️ CENT ACCOUNT PROTECTION:
# - Nới rộng Grid spacing để né Spread cao
# - Kiểm tra Spread trước khi mở lệnh
# - Equity Stop Loss để bảo vệ tài khoản
# -----------------------------------------------------------------------------

# Grid Parameters (Tinh chỉnh cho ít lệnh, khoảng cách gần hơn)
GRID_SPACING_PIPS = 20          # Khoảng cách grid: 20 pips (gần hơn so với 50)
GRID_LOT_MULTIPLIER = 0.5       # Hệ số lot
GRID_TP_PIPS = 40               # Take Profit: 40 pips (RR 2:1)
GRID_SL_PIPS = 20               # Stop Loss: 20 pips (RR 2:1)

# Dynamic Grid Levels - Giảm số lệnh
GRID_LEVELS = 2                 # Giá trị cơ bản: 2 mỗi phía (4 lệnh tổng)
GRID_LEVELS_MIN = 1             # Tối thiểu mỗi phía (1+1=2 lệnh) - thị trường volatile
GRID_LEVELS_MAX = 2             # Tối đa mỗi phía (2+2=4 lệnh) - thị trường sideway
GRID_MAX_ORDERS = 6             # Số lệnh pending tối đa (hard limit)
# Logic: ATR thấp → nhiều levels (sideway phù hợp grid)
#        ATR cao → ít levels (tránh bị cuốn vào trend)

# Dynamic Max Distance - Thu hẹp khoảng cách tối đa
GRID_MAX_DISTANCE_PIPS = 40     # Giá trị cơ bản (fallback) - giảm từ 100
GRID_MAX_DISTANCE_MIN = 10      # Khoảng cách tối thiểu (thị trường sideway)
GRID_MAX_DISTANCE_MAX = 40      # Khoảng cách tối đa (thị trường volatile)
GRID_DISTANCE_ATR_MULTIPLIER = 1.5  # Max Distance = ATR * multiplier
# Ví dụ: ATR = 30 pips → Max Distance = 30 * 1.5 = 45 pips

# Spread Protection
USE_SPREAD_CHECK = True         # Bật kiểm tra Spread trước khi mở Grid
GRID_MAX_SPREAD_PIPS = 50       # Spread tối đa cho phép (50 pips = 5.0 points XAUUSD)

# Equity Stop Loss (Bảo vệ toàn bộ tài khoản)
USE_EQUITY_STOP = True          # Bật Equity Stop Loss
EQUITY_STOP_PERCENT = 30        # Đóng toàn bộ Grid nếu vốn sụt 30%

# -----------------------------------------------------------------------------
# Dynamic Grid Adjustment - Dời lệnh chờ theo giá và thân nến
# -----------------------------------------------------------------------------
USE_DYNAMIC_GRID_ADJUSTMENT = True  # Bật/tắt chế độ dời lệnh động
GRID_REPOSITION_THRESHOLD_PIPS = 10 # Ngưỡng dời: Nếu giá cách lệnh >= 10 pips thì dời
GRID_CANDLE_BODY_OFFSET_PIPS = 5    # Offset từ đỉnh/đáy nến: BUY dưới Low 5 pips, SELL trên High 5 pips
GRID_MIN_CANDLE_BODY_PIPS = 3       # Bỏ qua nến có thân < 3 pips (doji/pin bar)
GRID_LOOKBACK_CANDLES = 3           # Số nến M1 để tính average body range
# Ví dụ: Nến M1 có High=2700, Low=2695, Body=5 pips
#   - BUY LIMIT mới = 2695 - 5 = 2690 (dưới đáy 5 pips)
#   - SELL LIMIT mới = 2700 + 5 = 2705 (trên đỉnh 5 pips)
