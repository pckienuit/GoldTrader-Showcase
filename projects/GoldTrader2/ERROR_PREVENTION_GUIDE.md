# 🛡️ Hướng Dẫn Ngăn Chặn Lỗi Tương Tự Trong Tương Lai

## ✅ Các Lỗi Đã Sửa (Feb 7, 2026)

### 1. UnicodeEncodeError - Emoji trong Log Messages
**Lỗi:** `'charmap' codec can't encode characters`  
**Nguyên nhân:** Windows console (cp1252) không support Unicode emojis  
**Fix:** Wrap stdout với UTF-8 codec + replace errors  
**File:** [utils.py](utils.py#L43-L50)

### 2. AttributeError - BufferedWriter.buffer
**Lỗi:** `'_io.BufferedWriter' object has no attribute 'buffer'`  
**Nguyên nhân:** Code wrap stdout nhiều lần (khi import multiple times)  
**Fix:** Check `hasattr(sys.stdout, 'buffer')` trước khi wrap  
**File:** [utils.py](utils.py#L47-L50)

### 3. CSV Parsing Error - Duplicate Headers
**Lỗi:** `Error tokenizing data. C error: Expected 18 fields in line 193, saw 19`  
**Nguyên nhân:** Duplicate header line ở giữa CSV file  
**Fix:** Use `on_bad_lines='skip'` + filter duplicate headers  
**Files:** 
- [learning_engine.py](learning_engine.py#L2094-L2124) - RL training
- [fix_trade_history_csv.py](fix_trade_history_csv.py) - Migration script

---

## 🎯 Best Practices Để Tránh Lỗi

### A. Logging & Encoding

#### ❌ KHÔNG làm:
```python
# BAD 1: Emojis trong logger
logger.warning("⚠️ High volatility detected")
logger.info("✅ Trade successful")

# BAD 2: Wrap stdout không check
sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, errors='replace')
```

#### ✅ NÊN làm:
```python
# GOOD 1: ASCII-safe characters
logger.warning("[!] High volatility detected")
logger.info("[OK] Trade successful")

# GOOD 2: Check before wrap
if hasattr(sys.stdout, 'buffer'):
    sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, errors='replace')
```

**Quy tắc:** 
- Chỉ dùng ASCII trong `logger.*()` calls
- Emojis OK trong `print()` statements (for terminal output)
- Luôn check attribute exists trước khi access

---

### B. CSV File Handling

#### ❌ KHÔNG làm:
```python
# BAD: No error handling
df = pd.read_csv('file.csv')
```

#### ✅ NÊN làm:
```python
# GOOD: Handle malformed lines
df = pd.read_csv(
    'file.csv',
    on_bad_lines='skip',  # Skip malformed lines
    encoding='utf-8',
    low_memory=False
)

# Remove duplicate headers
df = df[df['timestamp'] != 'timestamp']

# Ensure numeric columns
numeric_cols = ['profit_usd', 'profit_pips']
for col in numeric_cols:
    if col in df.columns:
        df[col] = pd.to_numeric(df[col], errors='coerce')
```

**Quy tắc:**
- Luôn handle `on_bad_lines` hoặc `error_bad_lines`
- Filter duplicate headers: `df[df['col'] != 'col']`
- Convert types explicitly với `errors='coerce'`

---

### C. File Writing - Prevent Duplicate Headers

#### ❌ KHÔNG làm:
```python
# BAD: Always write header
with open('file.csv', 'a') as f:
    writer = csv.writer(f)
    writer.writerow(['timestamp', 'ticket', ...])  # Every time!
    writer.writerow(data)
```

#### ✅ NÊN làm:
```python
# GOOD: Only write header if file new
if not os.path.exists('file.csv'):
    with open('file.csv', 'w') as f:
        writer = csv.writer(f)
        writer.writerow(['timestamp', 'ticket', ...])

# Then append data
with open('file.csv', 'a') as f:
    writer = csv.writer(f)
    writer.writerow(data)
```

**Quy tắc:**
- Check file exists trước khi write header
- Use mode `'w'` cho header, `'a'` cho data
- Never write header in append mode

---

### D. State Management - Singleton Pattern

#### ❌ KHÔNG làm:
```python
# BAD: Create new instance every time
def get_logger():
    return utils.setup_logging()  # New logger each time

# This causes multiple stdout wrapping!
```

#### ✅ NÊN làm:
```python
# GOOD: Use singleton
_logger_instance = None

def setup_logging():
    global _logger_instance
    if _logger_instance is not None:
        return _logger_instance
    
    # Setup only once
    _logger_instance = logging.getLogger("GoldGridBot")
    # ... configure ...
    
    return _logger_instance
```

**Quy tắc:**
- Use global singleton for stateful objects
- Check if already initialized
- Return existing instance if available

---

## 🔍 Code Review Checklist

Trước khi commit code mới, check:

### Logging
- [ ] No emojis in `logger.info/warning/error()` calls
- [ ] Use ASCII alternatives: `[!]` `[OK]` `[X]`
- [ ] Stdout wrapping has `hasattr()` check

### File I/O
- [ ] CSV reading uses `on_bad_lines='skip'`
- [ ] Duplicate header filtering in place
- [ ] Type conversion uses `errors='coerce'`
- [ ] Headers only written when file doesn't exist

### Error Handling
- [ ] Try-except blocks around I/O operations
- [ ] Graceful degradation on errors (don't crash)
- [ ] Meaningful error messages in logs

### Imports & State
- [ ] Singleton pattern for stateful resources
- [ ] Check if already initialized before re-init
- [ ] Clean up resources on shutdown

---

## 🧪 Testing Scripts

### Test 1: Logging UTF-8 Safety
```powershell
D:/GoldTrader2/.venv/Scripts/python.exe -c "import utils; logger = utils.setup_logging(); logger.warning('[!] Test'); print('OK')"
```

**Expected:** No errors, message logged

### Test 2: CSV Parsing
```powershell
D:/GoldTrader2/.venv/Scripts/python.exe -c "import pandas as pd; df = pd.read_csv('logs/live_trade_history.csv', on_bad_lines='skip'); print(f'Rows: {len(df)}')"
```

**Expected:** CSV loaded successfully, row count shown

### Test 3: Duplicate Import Safety
```powershell
D:/GoldTrader2/.venv/Scripts/python.exe -c "import utils; utils.setup_logging(); utils.setup_logging(); print('OK - No double wrap')"
```

**Expected:** No AttributeError

---

## 📋 Automated Checks

### Pre-Commit Hook (Optional)

Create `.git/hooks/pre-commit`:
```bash
#!/bin/bash

# Check for emojis in logger calls
if grep -r "logger\.\(info\|warning\|error\)" *.py | grep -E "[⚠️✅❌🎉]"; then
    echo "ERROR: Found emojis in logger calls!"
    echo "Use ASCII alternatives: [!] [OK] [X]"
    exit 1
fi

# Check for unsafe stdout wrapping
if grep -r "sys.stdout.buffer" *.py | grep -v "hasattr"; then
    echo "ERROR: Unsafe stdout wrapping without hasattr() check!"
    exit 1
fi

echo "Pre-commit checks passed!"
```

---

## 🚨 Emergency Recovery

### If Bot Crashes with Encoding Error:

1. **Check log for emoji:**
```powershell
Select-String -Path "*.py" -Pattern 'logger\.(info|warning|error).*[⚠️✅❌]'
```

2. **Replace with ASCII:**
```powershell
# Find and replace manually or use script
```

3. **Restart bot**

### If CSV Parsing Fails:

1. **Run CSV fixer:**
```powershell
D:/GoldTrader2/.venv/Scripts/python.exe fix_trade_history_csv.py
```

2. **Backup created automatically**

3. **Verify:**
```powershell
$lines = Get-Content logs\live_trade_history.csv
($lines[0] -split ',').Length  # Should show 19
```

---

## 📊 Monitoring

### Daily Health Check Commands:

```powershell
# 1. Check for encoding errors in recent logs
Select-String -Path "logs\gold_grid_bot.log" -Pattern "UnicodeEncodeError|AttributeError" | Select-Object -Last 5

# 2. Verify CSV integrity
$lines = Get-Content logs\live_trade_history.csv
$headers = $lines | Where-Object { $_ -match '^timestamp,ticket' }
Write-Host "Header lines found: $($headers.Count)" -ForegroundColor $(if ($headers.Count -eq 1) {'Green'} else {'Red'})

# 3. Check for duplicate imports
Select-String -Path "logs\gold_grid_bot.log" -Pattern "initialized" | Select-Object -Last 10
```

---

## 📚 Related Documentation

- [UNICODE_FIX_DOCUMENTATION.md](UNICODE_FIX_DOCUMENTATION.md) - Unicode encoding details
- [ONLINE_LEARNING_MONITORING.md](ONLINE_LEARNING_MONITORING.md) - Online learning health checks
- [fix_trade_history_csv.py](fix_trade_history_csv.py) - CSV migration tool

---

## ✅ Version History

| Date | Issue | Fix | Status |
|------|-------|-----|--------|
| 2026-02-07 | UnicodeEncodeError with emojis | UTF-8 wrapper | ✅ Fixed |
| 2026-02-07 | BufferedWriter.buffer AttributeError | hasattr() check | ✅ Fixed |
| 2026-02-07 | CSV duplicate headers | on_bad_lines='skip' | ✅ Fixed |

---

## 🎯 Summary - Prevention Checklist

**Mỗi khi code mới:**

1. ✅ No emojis in logger calls
2. ✅ Check `hasattr()` before accessing attributes
3. ✅ Handle CSV parsing errors gracefully
4. ✅ Don't write duplicate headers
5. ✅ Use singleton pattern for stateful objects
6. ✅ Test with multiple imports
7. ✅ Add try-except around I/O
8. ✅ Log errors meaningfully

**Trước khi deploy:**

1. ✅ Run test scripts
2. ✅ Check pre-commit hooks
3. ✅ Verify CSV integrity
4. ✅ Test logging safety
5. ✅ Review error handling

**Khi phát hiện lỗi:**

1. ✅ Fix root cause (không chỉ symptom)
2. ✅ Add prevention logic
3. ✅ Update documentation
4. ✅ Create test case
5. ✅ Share với team

---

**Nhớ:** Prevention > Detection > Recovery! 🛡️
