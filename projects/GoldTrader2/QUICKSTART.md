# 🎯 Quick Start Commands

## Start Dashboard

```powershell
# Windows
.\START_DASHBOARD.bat

# Or manual:
cd dashboard
npm install  # First time only
npm run dev
```

## Start Bot

```powershell
# Windows
.\START_BOT.bat

# Or manual:
python main.py --live
```

## Both Together

**Terminal 1 (Bot):**
```powershell
.\START_BOT.bat
```

**Terminal 2 (Dashboard):**
```powershell
.\START_DASHBOARD.bat
```

---

## URLs

- **Dashboard:** http://localhost:3000
- **Supabase:** https://supabase.com/dashboard/project/qqiaeobugsfuthccgvhf

---

## Status Check

```powershell
# Check bot is running
Get-Process python

# Check dashboard is running
# Should show "VITE" in terminal

# Check cloud sync
Get-Content logs\*.log | Select-Object -Last 20 | Select-String "Cloud"
```

---

## Troubleshooting

**Dashboard not loading?**
```powershell
cd dashboard
rm -rf node_modules package-lock.json
npm install
npm run dev
```

**Bot not syncing to cloud?**
```powershell
# Check .env file exists
Test-Path .env

# Check credentials
Get-Content .env | Select-String "SUPABASE"
```

**No data in dashboard?**
1. Bot must be running
2. Check bot logs for "Cloud reporting enabled"
3. Wait 10-20 seconds for first sync
4. Refresh dashboard

---

## Production Build

```powershell
cd dashboard
npm run build
npm run preview
```

Deploys to: `dashboard/dist/`
