# 📊 CHIẾN THUẬT TRADING BOT - TÓM TẮT CHI TIẾT

**Cập nhật:** 6 tháng 2, 2026

---

## 🎯 **TỔNG QUAN CHIẾN THUẬT**

Bot sử dụng **2 chiến thuật chính**:
1. **GRID Trading** - Đặt lệnh lưới ở các mức giá cách đều
2. **TREND FOLLOWING** - Trade theo xu hướng mạnh

---

## 🔄 **CHIẾN THUẬT THEO TỪNG REGIME**

### 1️⃣ **SIDEWAYS** (ADX < 20)
**Thị trường đi ngang - Tốt nhất cho Grid**

| Tham số | Giá trị |
|---------|---------|
| **Chiến thuật chính** | GRID Trading |
| **Grid Step** | 20 pips (base) × session multiplier |
| **Take Profit** | 80 pips × session multiplier |
| **Stop Loss** | 50 pips × session multiplier |
| **Max Grid Positions** | 1 (giảm từ 2) |
| **Trend Following** | ❌ KHÔNG |
| **Tình trạng** | ✅ **HOẠT ĐỘNG** - Grid enabled |

**Điều kiện vào lệnh:**
- Grid đặt tự động xung quanh giá hiện tại
- Không có filter RSI/Z-Score (filter disabled)
- Near-fill: Execute khi giá cách pending order < 5 pips

**Quản lý lệnh:**
- Breakeven: +10 pips -> move SL to +5 pips
- Trailing Stop (Grid): Sau +15 pips -> trail 8 pips

---

### 2️⃣ **MILD_TREND** (ADX 20-25)
**Xu hướng nhẹ - Cẩn thận với Grid**

| Tham số | Giá trị |
|---------|---------|
| **Chiến thuật chính** | GRID (có thể bị tắt bởi Adaptive) |
| **Grid Step** | 20 pips × session × 1.2 (rộng hơn) |
| **Take Profit** | 80 pips × session multiplier |
| **Stop Loss** | 50 pips × session multiplier |
| **Max Grid Positions** | 1 |
| **Trend Following** | ❌ KHÔNG |
| **Bảo vệ** | Tạm ngừng sau 3 loss liên tiếp (20 phút) |
| **Tình trạng** | ⚠️ **CÓ THỂ BỊ TẮT** - Adaptive decides |

**Lưu ý:**
- Adaptive Engine có thể tắt Grid trong MILD_TREND nếu thua lỗ
- Hurst < 0.45: Mean reverting -> OK
- Hurst > 0.55: Trending -> Nguy hiểm

---

### 3️⃣ **TRENDING** (ADX 25-40)
**Xu hướng rõ ràng - TREND FOLLOWING**

| Tham số | Giá trị |
|---------|---------|
| **Chiến thuật chính** | **TREND FOLLOWING** |
| **Grid Trading** | ❌ PAUSE (nguy hiểm) |
| **TF Stop Loss** | 55 pips |
| **TF Take Profit** | 110 pips |
| **Max TF Positions** | 3 |
| **Direction** | Theo DI+ vs DI- |
| **Tình trạng** | ✅ **HOẠT ĐỘNG** |

**Điều kiện vào lệnh TF:**
```
✅ Điều kiện BẮT BUỘC:
- ADX >= 30 (học từ Adaptive, base = 25)
- |DI+ - DI-| > 10 (xu hướng rõ ràng)
- Hurst >= 0.55 (trending market)
- M1 & M15 trend cùng hướng (MTF Confluence)

⚠️ Bảo vệ:
- Max floating loss: 5% per position
- Pause sau 2 loss liên tiếp (45 phút)
- ADX declining -> Skip entry
```

**Override MTF Conflict:**
Khi M1 tín hiệu RẤT MẠNH, vẫn vào lệnh dù M15 conflict:
- ADX >= 45, HOẶC
- |DI+ - DI-| >= 25, HOẶC
- RSI <= 25 (extreme oversold) / >= 75 (extreme overbought), HOẶC
- 5+ nến liên tiếp cùng hướng
-> **Giảm 50% lot size khi override**

**Quản lý lệnh (PURE TRAILING SL - MỚI):**
- ❌ KHÔNG đặt TP cố định -> Để lợi nhuận chạy theo trend
- Trailing SL theo 4 bước:
  - **Breakeven**: Sau +8 pips -> SL = Entry + 3 pips (bảo vệ sớm)
  - **Step 1**: Sau +15 pips -> Trail 10 pips sau giá
  - **Step 2**: Sau +40 pips -> Trail 8 pips (siết chặt)
  - **Step 3**: Sau +80 pips -> Trail 5 pips (khoá phần lớn lợi nhuận)
- Cập nhật mỗi nến M1
- Đóng nếu trend đảo chiều
- Đóng TẤT CẢ khi chuyển sang PENDING_BREAKOUT

---

### 4️⃣ **STRONG_TREND** (ADX > 40)
**Xu hướng mạnh - RẤT NGUY HIỂM**

| Tham số | Giá trị |
|---------|---------|
| **Chiến thuật chính** | TREND FOLLOWING (giảm size) |
| **Grid Trading** | ❌ PAUSE |
| **TF Lot Size** | 50% bình thường |
| **TF Stop Loss** | 55 pips |
| **TF Take Profit** | 110 pips |
| **Max TF Positions** | 3 |
| **Tình trạng** | ✅ HOẠT ĐỘNG (nhưng giảm size) |

**Điều kiện:**
- Tất cả điều kiện TRENDING +
- ADX > 40
- Hurst >= 0.55

**Lưu ý:**
- Giảm 50% lot size (rủi ro cao)
- Nếu `STRONG_TREND_TRADE_ENABLED = False` -> PAUSE hoàn toàn

---

### 5️⃣ **PENDING_BREAKOUT**
**Bollinger Squeeze - Chuẩn bị breakout**

| Tham số | Giá trị |
|---------|---------|
| **Chiến thuật chính** | ❌ PAUSE (mặc định) |
| **Grid Trading** | Có thể trade (nếu Adaptive cho phép) |
| **Trend Following** | ❌ ĐÓNG TẤT CẢ lệnh TF |
| **Tình trạng** | ⚠️ **TẠM NGỪNG** |

**Điều kiện xác định:**
- Bollinger Bands squeeze (width < 20th percentile)
- Thị trường co hẹp, chuẩn bị bùng nổ

**Hành vi:**
1. Đóng NGAY TẤT CẢ Trend Following positions
2. Tạm ngừng Grid (nếu Adaptive tắt `PENDING_BREAKOUT_TRADE_ENABLED`)
3. Đợi breakout direction rõ ràng

**Kết quả thực tế:**
- 9 giao dịch
- Win rate: 33.3% (tệ)
- Loss: $-26.15
-> **Nên tắt hoàn toàn**

---

## 🕐 **CHIẾN THUẬT THEO SESSION**

### 📍 **ASIA SESSION** (00:00 - 08:00 UTC)
**Đi ngang, volatility thấp**

| Tham số | Giá trị |
|---------|---------|
| **Grid Step** | 20 × 0.8 = **16 pips** (grid dày) |
| **Take Profit** | 80 × 0.7 = **56 pips** (TP ngắn) |
| **Stop Loss** | 50 × 0.8 = **40 pips** (SL ngắn) |
| **Max Positions** | 3 |
| **Lot Multiplier** | 1.0 (học từ Adaptive) |
| **Phù hợp** | ✅ GRID Trading |

**Đặc điểm:**
- Thị trường trầm, sideways nhiều
- Grid hoạt động tốt
- Ít trend following

---

### 📍 **EUROPE SESSION** (08:00 - 13:00 UTC)
**Volatility trung bình-cao**

| Tham số | Giá trị |
|---------|---------|
| **Grid Step** | 20 × 1.3 = **26 pips** (rộng hơn) |
| **Take Profit** | 80 × 1.2 = **96 pips** |
| **Stop Loss** | 50 × 1.2 = **60 pips** |
| **Max Positions** | 1 (AN TOÀN) |
| **RSI Filter** | ✅ Enabled (< 40 BUY, > 60 SELL) |
| **Z-Score Filter** | ✅ Enabled (|Z| > 1.0) |
| **Lot Multiplier** | Học từ Adaptive |
| **Phù hợp** | ⚠️ Grid CẨN THẬN + TF |

**Đặc điểm:**
- Volatility cao, nhiều tin tức
- Chỉ 1 position để bảo vệ
- Filter nghiêm ngặt hơn
- **Kết quả thực tế: THUA LỖ NẶNG** (giờ 8:00 = 85% tổng thua lỗ)

---

### 📍 **EU-US OVERLAP** (13:00 - 17:00 UTC)
**Volatility CAO NHẤT**

| Tham số | Giá trị |
|---------|---------|
| **Grid Step** | 20 × 1.5 = **30 pips** (rất rộng) |
| **Take Profit** | 80 × 1.3 = **104 pips** |
| **Stop Loss** | 50 × 1.3 = **65 pips** |
| **Max Positions** | 1 (RỦI RO CAO) |
| **Lot Multiplier** | 1.0 (học từ Adaptive) |
| **Phù hợp** | ✅ TREND FOLLOWING |

**Đặc điểm:**
- Volatility cực cao
- Nhiều trend mạnh
- Grid nguy hiểm, ưu tiên TF
- **Kết quả thực tế: TỐT** (giờ 16:00 = 80% win rate)

---

### 📍 **US SESSION** (17:00 - 00:00 UTC)
**Volatility giảm dần**

| Tham số | Giá trị |
|---------|---------|
| **Grid Step** | 20 × 1.2 = **24 pips** |
| **Take Profit** | 80 × 1.1 = **88 pips** |
| **Stop Loss** | 50 × 1.1 = **55 pips** |
| **Max Positions** | 2 |
| **Lot Multiplier** | 1.0 (học từ Adaptive) |
| **Phù hợp** | ✅ Grid + TF |

**Đặc điểm:**
- Volatility trung bình
- Vừa Grid vừa TF
- **Kết quả thực tế: TỐT** (giờ 17:00 = 100% win rate)

---

### 📍 **NIGHT (NO TRADE)** (Thứ 7-8)
**KHÔNG TRADE**

| Tham số | Giá trị |
|---------|---------|
| **Trading** | ❌ DISABLED |
| **Max Positions** | 0 |
| **Description** | Weekend - No liquidity |

---

## 🎛️ **ADAPTIVE PARAMETER ENGINE**

Bot tự học và điều chỉnh tham số dựa trên lịch sử trade thực tế:

### **Các tham số được học:**
1. **Grid Trading**
   - `GRID_ENABLED` - Bật/tắt Grid
   - `GRID_MILD_TREND_ENABLED` - Grid trong MILD_TREND
   - Win rate theo từng regime

2. **Trend Following**
   - `TF_ADX_MIN_THRESHOLD` - ADX tối thiểu (hiện tại: 30)
   - `TF_MAX_CONSECUTIVE_LOSSES` - Pause sau N loss
   - `TF_PAUSE_MINUTES` - Thời gian pause

3. **Session Multipliers**
   - `SESSION_ASIA_LOT_MULTIPLIER`
   - `SESSION_EUROPE_LOT_MULTIPLIER`
   - `SESSION_US_LOT_MULTIPLIER`
   - `SESSION_OVERLAP_LOT_MULTIPLIER`

4. **Dangerous Hours**
   - Tự động phát hiện giờ thua lỗ nhiều
   - Hiện tại: Giờ 8:00 (EUROPE) là nguy hiểm nhất

5. **Regime-specific**
   - `PENDING_BREAKOUT_TRADE_ENABLED` - Trade trong breakout
   - `SIDEWAYS_ENABLED` - Grid trong sideways
   - `STRONG_TREND_ENABLED` - Trade trong strong trend

---

## 📊 **KẾT QUẢ THỰC TẾ (71 giao dịch có regime)**

### **Theo Regime:**
| Regime | GD | Win Rate | Profit | Avg/GD |
|--------|-----|----------|--------|--------|
| STRONG_TREND | 3 | 100% | $+3.28 | $+1.09 |
| MILD_TREND | 2 | 50% | $-1.88 | $-0.94 |
| PENDING_BREAKOUT | 9 | 33.3% | $-26.15 | $-2.91 |
| **TRENDING** | **57** | **45.6%** | **$-64.58** | **$-1.13** |

**Vấn đề lớn nhất:** TRENDING regime thua lỗ nhiều nhất!

### **Theo Session:**
| Session | Giờ | Result |
|---------|-----|--------|
| ASIA | 00:00-08:00 | ⚠️ Dữ liệu ít |
| **EUROPE** | **08:00** | ❌ **THUA NẶNG** ($-1,453) |
| EUROPE | 11:00 | ❌ Thua ($-460) |
| EU-US OVERLAP | 16:00 | ✅ **TỐT** (+80% WR) |
| US | 17:00 | ✅ **XUẤT SẮC** (100% WR) |

---

## ⚠️ **VẤN ĐỀ HIỆN TẠI**

1. **TRENDING regime thua lỗ** - 57 GD, chỉ 45.6% win rate
2. **Giờ 8:00 (EUROPE) cực kỳ nguy hiểm** - 85% tổng thua lỗ
3. **PENDING_BREAKOUT kém hiệu quả** - 33.3% win rate
4. **Grid positions quá ít** - Max 1 position, thiếu cơ hội

---

## 💡 **KHUYẾN NGHỊ CẢI THIỆN**

### **Ngay lập tức:**
1. ✅ **TẮT trading giờ 8:00-9:00** (EUROPE mở cửa)
2. ✅ **TẮT PENDING_BREAKOUT trading**
3. ✅ **Tăng TF_ADX_MIN_THRESHOLD lên 35** (yêu cầu trend mạnh hơn)
4. ⚠️ **Review lại điều kiện TF entry** trong TRENDING

### **Dài hạn:**
1. Cải thiện MTF Confluence filter
2. Thêm Volume analysis
3. Thêm Support/Resistance detection
4. Optimize breakeven/trailing stop levels

---

## 📝 **GHI CHÚ**

- Tất cả giá trị trên là **DEFAULTS**
- **Adaptive Engine** sẽ override dựa trên performance thực tế
- Cần ít nhất 100 giao dịch để Adaptive hoạt động tốt
- Bot tự động retrain model mỗi 3 ngày
