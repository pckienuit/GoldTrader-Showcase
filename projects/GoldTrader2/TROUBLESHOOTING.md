# 🔍 Troubleshooting: Dashboard Hiển Thị "No bot status available"

## ❌ Vấn đề

Dashboard đã chạy thành công ở http://localhost:3000 nhưng hiển thị:
- "No bot status available"
- "No open positions"  
- "No trades yet"

## ✅ Nguyên nhân

**Bot chưa chạy** hoặc **Cloud Reporting chưa sync dữ liệu**

## 🔧 Giải pháp

### Bước 1: Kiểm tra Bot có đang chạy không

```powershell
# Check Python processes
Get-Process python* -ErrorAction SilentlyContinue
```

**Nếu KHÔNG thấy process python** -> Bot chưa chạy -> Đi đến Bước 2

**Nếu THẤY process python** -> Bot đang chạy -> Đi đến Bước 3

---

### Bước 2: Khởi động Bot

#### Option A: Dùng batch script (Khuyến nghị)
```powershell
.\START_BOT.bat
```

#### Option B: Chạy trực tiếp
```powershell
# QUAN TRỌNG: Phải dùng --live mode để bot thật sự trade
python main.py --live

# Hoặc backtest mode (không trade thật)
python main.py --backtest
```

#### Option C: Dùng run_bot.py
```powershell
python run_bot.py
```

**Chờ 10-20 giây** để bot sync lần đầu, sau đó refresh dashboard (F5)

---

### Bước 3: Kiểm tra Cloud Reporting Config

#### 3.1. Verify config.py
```powershell
# Mở file và tìm dòng này:
notepad config.py

# Tìm section CLOUD REPORTING - phải có:
CLOUD_REPORTING_ENABLED = True  # ← Phải là True
CLOUD_SYNC_INTERVAL_SECONDS = 10
```

**Nếu = False** -> Sửa thành `True`, lưu file, restart bot

#### 3.2. Verify .env file
```powershell
notepad .env

# Phải có 3 dòng này (không có dòng trống):
SUPABASE_URL=https://qqiaeobugsfuthccgvhf.supabase.co
SUPABASE_ANON_KEY=eyJhbGciOiJI...
BOT_ID=gold_trader_01
```

**Nếu thiếu** -> Copy từ .env.template

---

### Bước 4: Kiểm tra Bot Logs

```powershell
# Nếu bot chạy bằng main.py, logs sẽ in ra console
# Tìm các dòng này:

✅ GOOD (Cloud reporting OK):
"Cloud reporting enabled, syncing to Supabase..."
"CloudReporter initialized successfully"
"Synced bot status to cloud"

❌ BAD (Có lỗi):
"Failed to sync to Supabase: [error message]"
"Cloud reporting disabled due to repeated errors"
```

**Nếu thấy lỗi** -> Copy error message -> Đi đến Bước 5

---

### Bước 5: Test Supabase Connection

```powershell
# Chạy test script
python test_cloud_connection.py
```

**Expected output:**
```
✅ Environment variables loaded
✅ Supabase client initialized
✅ Successfully synced to cloud
```

**Nếu thất bại:**

#### Lỗi: "SUPABASE_URL not found"
-> File .env chưa có hoặc sai tên
-> **Fix:** Rename `.env.template` -> `.env`, điền credentials

#### Lỗi: "Invalid API key"
-> SUPABASE_ANON_KEY sai hoặc expired
-> **Fix:** Vào Supabase dashboard > Settings > API > Copy lại anon key mới

#### Lỗi: "Connection timeout" / "Network error"
-> VPS không có internet hoặc Supabase bị chặn firewall
-> **Fix:** Kiểm tra internet, ping supabase.co

---

### Bước 6: Verify Supabase Database

#### 6.1. Check Tables Exist
1. Vào https://supabase.com/dashboard
2. Chọn project `qqiaeobugsfuthccgvhf`
3. Mở **Table Editor**
4. Phải thấy 5 tables:
   - ✅ bot_status
   - ✅ open_positions
   - ✅ trade_history
   - ✅ daily_summary
   - ✅ alerts

**Nếu KHÔNG thấy** -> Tables chưa được tạo -> Đi đến Bước 6.2

#### 6.2. Create Tables (Nếu chưa có)
1. Mở **SQL Editor** trong Supabase
2. Copy toàn bộ file `supabase_schema.sql`
3. Paste vào SQL Editor
4. Click **Run**
5. Verify: Quay lại Table Editor, check 5 tables đã có

---

### Bước 7: Manual Data Check

#### 7.1. Check bot_status table
```sql
-- Run trong Supabase SQL Editor
SELECT * FROM bot_status WHERE bot_id = 'gold_trader_01';
```

**Expected:**
- Nếu có data -> Bot đã sync OK, dashboard có thể lỗi frontend
- Nếu KHÔNG có data -> Bot chưa sync được

#### 7.2. Insert test data
```sql
-- Thêm 1 row test để check dashboard hoạt động
INSERT INTO bot_status (
  bot_id, status, balance, equity, margin_used, 
  free_margin, open_positions_count, regime, trend, 
  session, last_price, last_updated
) VALUES (
  'gold_trader_01', 'running', 10000.00, 10000.00, 
  0.00, 10000.00, 0, 'TESTING', 'NEUTRAL', 
  'ASIA', 2650.00, NOW()
);
```

**Refresh dashboard** -> Nếu hiện data -> Dashboard OK, vấn đề là bot chưa sync

---

## 🎯 Quick Checklist

### Pre-flight Check
- [ ] Bot đang chạy (`Get-Process python*`)
- [ ] File `.env` tồn tại và có 3 keys
- [ ] `config.py` có `CLOUD_REPORTING_ENABLED = True`
- [ ] Supabase có 5 tables (bot_status, open_positions, trade_history, daily_summary, alerts)
- [ ] Internet connection OK
- [ ] Dashboard chạy ở http://localhost:3000

### Nếu vẫn không có data:
1. **Stop bot** (Ctrl+C)
2. **Clear cache:**
   ```powershell
   Remove-Item logs\bot_state.json -ErrorAction SilentlyContinue
   ```
3. **Restart bot:**
   ```powershell
   python main.py --live
   ```
4. **Watch console** cho message "Synced bot status to cloud"
5. **Wait 15 seconds**
6. **Refresh dashboard** (Ctrl+Shift+R - hard refresh)

---

## 🐛 Common Errors

### Error 1: "No module named 'supabase'"
```powershell
pip install -r requirements.txt
```

### Error 2: "python-dotenv error parsing .env"
-> File .env có ký tự đặc biệt hoặc SQL code
-> **Fix:** Xóa mọi thứ trừ 3 dòng SUPABASE_URL, SUPABASE_ANON_KEY, BOT_ID

### Error 3: "Port 3000 already in use"
```powershell
# Kill process
netstat -ano | findstr :3000
taskkill /PID <PID> /F

# Hoặc dùng port khác
cd dashboard
npm run dev -- --port 3001
```

### Error 4: Dashboard stuck on loading
-> Supabase client lỗi hoặc CORS issue
-> **Fix:** 
1. Check browser console (F12)
2. Check Supabase keys trong `dashboard/.env.local`
3. Verify Supabase RLS policies enabled

---

## 📞 Still Not Working?

### Debug Steps:

**1. Check bot console output**
```powershell
# Có thấy các dòng này không?
"Cloud reporting enabled"
"Synced bot status to cloud"
"Synced 0 positions to cloud"
```

**2. Check dashboard browser console (F12)**
```javascript
// Có lỗi nào không?
// Common errors:
- "Failed to fetch" -> Supabase connection issue
- "Invalid API key" -> Dashboard .env.local sai
- "CORS error" -> RLS policy issue
```

**3. Check Supabase logs**
- Dashboard > Logs > Database
- Xem có queries từ bot không
- Xem có errors không

**4. Verify realtime enabled**
```sql
-- Run trong SQL Editor
SELECT * FROM pg_publication;
-- Phải thấy publication "supabase_realtime"
```

---

## ✅ Success Indicators

Dashboard hoạt động chính xác khi:

1. ✅ Status card hiện:
   - Balance: $10,000 (hoặc số thật)
   - Status badge: "Running" (màu xanh)
   - Last updated: "a few seconds ago"

2. ✅ Console log (F12) hiện:
   ```
   Supabase client initialized
   Subscribed to bot_status changes
   Subscribed to positions changes
   ```

3. ✅ sau mỗi 10 giây:
   - "Last updated" timestamp thay đổi
   - Console log: "Received bot status update"

4. ✅ Khi bot đóng/mở lệnh:
   - Positions table update ngay lập tức
   - Trade history thêm trade mới

---

## 🚀 Quick Fix Summary

```powershell
# Full reset procedure (5 phút)

# 1. Stop everything
taskkill /F /IM python.exe /T

# 2. Verify config
notepad config.py  # Check CLOUD_REPORTING_ENABLED = True
notepad .env       # Check 3 keys present

# 3. Test connection
python test_cloud_connection.py

# 4. Clear state
Remove-Item logs\bot_state.json -ErrorAction SilentlyContinue

# 5. Start bot (NEW TERMINAL)
python main.py --live

# 6. Wait for sync
Start-Sleep -Seconds 15

# 7. Start dashboard (ANOTHER TERMINAL)
cd dashboard
npm run dev

# 8. Open browser
# http://localhost:3000

# 9. Hard refresh
# Ctrl+Shift+R

# 10. Check console
# F12 -> Console tab -> Look for "Subscribed to..."
```

**Thời gian:** Bot sync lần đầu mất 10-20 giây, sau đó update mỗi 10 giây.

---

## 🎓 How It Works

```
[Bot Process]
    ↓ Every 10s
cloud_reporter.sync_status()
    ↓
INSERT/UPDATE bot_status table in Supabase
    ↓
Supabase Realtime broadcasts via WebSocket
    ↓
Dashboard receives UPDATE event
    ↓
useBotStatus() hook updates React state
    ↓
StatusCard re-renders with new data
```

**Timeline:**
- T+0s: Bot calls sync_status()
- T+0.1s: Supabase receives data
- T+0.3s: Dashboard receives realtime event
- T+0.4s: React re-renders UI

**Total latency:** ~400ms từ bot -> dashboard

---

Nếu sau tất cả các bước trên vẫn không được, hãy cung cấp:
1. Bot console output (20 dòng cuối)
2. Dashboard browser console (F12)
3. Supabase logs (Database > Logs)
4. File config.py (section CLOUD REPORTING)
5. File .env (ẩn phần key đi)
