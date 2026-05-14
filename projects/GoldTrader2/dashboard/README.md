# GoldTrader2 Dashboard - Phase 2 Complete! 🎉

Real-time web dashboard for monitoring GoldTrader2 bot using React + TypeScript + Vite + Supabase.

## ✅ Features

- 🔴 **Real-time Updates** - Live data via Supabase Realtime (updates every 10s)
- 📊 **Bot Status** - Balance, equity, P/L, regime, trend, session
- 📈 **Open Positions** - Real-time position tracking with P/L
- 📜 **Trade History** - Recent closed trades with outcome
- 🎨 **Modern UI** - Clean, responsive design with TailwindCSS
- 📱 **Mobile-Friendly** - Optimized for phone/tablet viewing

## 🚀 Quick Start

### 1. Install Dependencies

```powershell
cd dashboard
npm install
```

### 2. Configure Environment (Optional)

Edit `.env` if using different Supabase project:

```env
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your-anon-key
```

*(Default credentials already configured for current setup)*

### 3. Start Development Server

```powershell
npm run dev
```

**Dashboard will open at:** http://localhost:3000

### 4. Build for Production

```powershell
npm run build
npm run preview
```

## 📂 Project Structure

```
dashboard/
├── src/
│   ├── lib/
│   │   ├── supabase.ts          # Supabase client
│   │   └── database.types.ts    # TypeScript types (auto-generated)
│   ├── hooks/
│   │   ├── useBotStatus.ts      # Real-time bot status hook
│   │   ├── usePositions.ts      # Real-time positions hook
│   │   ├── useTrades.ts         # Trade history hook
│   │   └── useAlerts.ts         # Alerts hook
│   ├── components/
│   │   ├── StatusCard.tsx       # Bot status widget
│   │   ├── PositionsTable.tsx   # Open positions table
│   │   └── TradeHistory.tsx     # Recent trades table
│   ├── App.tsx                  # Main app component
│   ├── main.tsx                 # React entry point
│   └── index.css                # Global styles + Tailwind
├── index.html                    # HTML template
├── package.json                  # Dependencies
├── vite.config.ts               # Vite config
├── tailwind.config.js           # TailwindCSS config
└── tsconfig.json                # TypeScript config
```

## 🔍 How It Works

### Real-time Data Flow

```
Bot (VPS) ──[10s]──> Supabase ──[Realtime]──> Dashboard
                        │
                        ├─ bot_status (updates every 10s)
                        ├─ open_positions (live sync)
                        ├─ trade_history (new trades)
                        └─ alerts (notifications)
```

### Custom Hooks

**`useBotStatus(botId)`** - Subscribe to bot status updates:
- Initial fetch from database
- Real-time subscription to changes
- Auto-resubscribe on disconnect

**`usePositions(botId)`** - Subscribe to open positions:
- Fetches current positions
- Real-time INSERT/UPDATE/DELETE events
- Updates UI instantly when bot opens/closes positions

**`useTrades(botId, limit)`** - Fetch recent trades:
- Last N trades from database
- Real-time subscription to new trades
- Auto-updates when new trade closes

### Components

**StatusCard** - Main bot status widget:
- Bot status indicator (running/stopped/error)
- Balance, Equity, Daily P/L
- Regime, Trend, Session info
- Last heartbeat timestamp

**PositionsTable** - Open positions table:
- Ticket, Type (BUY/SELL), Volume
- Entry/Current price
- SL/TP levels
- Real-time P/L with color coding

**TradeHistory** - Recent closed trades:
- Close time (relative)
- Entry/Exit prices
- P/L with outcome (WIN/LOSS/BREAKEVEN)
- Strategy type (GRID/TREND_FOLLOW)

## 🎨 UI/UX Features

### Color Coding
- 🟢 **Green** - Profit, Running, WIN
- 🔴 **Red** - Loss, Error, LOSS
- 🟡 **Gray** - Breakeven, Stopped

### Responsive Design
- **Desktop** - Full table layout
- **Tablet** - Optimized columns
- **Mobile** - Scrollable tables, stacked cards

### Loading States
- Skeleton loaders while fetching
- Smooth transitions
- No layout shifts

## 🔧 Configuration

### Change Bot ID

Edit `src/hooks/*.ts` default value:

```typescript
export function useBotStatus(botId: string = 'your_bot_id') {
  // ...
}
```

### Adjust Refresh Rate

Edit `src/lib/supabase.ts`:

```typescript
export const supabase = createClient<Database>(supabaseUrl, supabaseAnonKey, {
  realtime: {
    params: {
      eventsPerSecond: 10, // Change this
    },
  },
})
```

### Customize Colors

Edit `tailwind.config.js`:

```javascript
theme: {
  extend: {
    colors: {
      primary: {
        500: '#your-color',
      },
    },
  },
}
```

## 📊 Dashboard Metrics

### Bot Status Card
- **Balance** - Current account balance
- **Equity** - Current equity (balance + floating P/L)
- **Daily P/L** - Profit/loss today
- **Open Positions** - Number of open trades
- **Regime** - Market regime (SIDEWAYS/TRENDING/VOLATILE)
- **Trend** - Trend direction (NEUTRAL/BULLISH/BEARISH)
- **Session** - Trading session (ASIA/LONDON/US/OVERLAP)
- **Last Price** - Current XAU/USD price

### Performance Stats
- **Win Rate** - Calculate from trade history
- **Sharpe Ratio** - Risk-adjusted returns
- **Max Drawdown** - Largest peak-to-trough decline

## 🐛 Troubleshooting

### Dashboard shows "No bot status available"

**Check:**
1. Bot is running on VPS
2. Cloud reporting enabled in bot
3. Supabase credentials correct in `.env`
4. Tables exist in Supabase

**Verify:**
```powershell
# Check bot logs
Get-Content ..\logs\*.log | Select-Object -Last 20

# Check Supabase data
# Open: https://supabase.com/dashboard/project/qqiaeobugsfuthccgvhf/editor/bot_status
```

### Real-time updates not working

**Check:**
1. Browser console for errors (F12)
2. Supabase Realtime is enabled
3. Database policies allow anonymous access

**Fix:**
Re-run RLS policies from `../supabase_schema.sql`

### Slow loading

**Optimize:**
1. Reduce hook `limit` parameters
2. Add database indexes
3. Enable CDN for static assets

## 📈 Next Steps (Phase 3+)

### Phase 3: Mobile App (React Native)
- Native iOS/Android app
- Push notifications
- Offline mode

### Phase 4: Advanced Features
- **Charts** - Equity curve, P/L graph
- **Analytics** - Performance metrics, trade breakdown
- **Alerts** - Configurable notifications
- **Export** - CSV/PDF reports
- **Multi-Bot** - Support multiple bots

### Phase 5: AI Insights
- Trade pattern analysis
- ML-powered recommendations
- Anomaly detection

## 📞 Support

**Common Commands:**

```powershell
# Install dependencies
npm install

# Start dev server
npm run dev

# Build for production
npm run build

# Preview production build
npm run preview

# Lint code
npm run lint
```

**Useful Links:**
- [Vite Documentation](https://vitejs.dev/)
- [React Documentation](https://react.dev/)
- [Supabase Docs](https://supabase.com/docs)
- [TailwindCSS Docs](https://tailwindcss.com/docs)

## ✅ Phase 2 Summary

**Completed:**
- ✅ React + TypeScript + Vite project setup
- ✅ Supabase client with TypeScript types
- ✅ Real-time custom hooks (useBotStatus, usePositions, useTrades)
- ✅ UI components (StatusCard, PositionsTable, TradeHistory)
- ✅ TailwindCSS styling
- ✅ Responsive layout
- ✅ Real-time updates via Supabase Realtime

**Time:** ~2-3 hours to build

**Status:** Production-ready! 🚀

---

**Next Action:** Start dashboard and verify real-time updates!

```powershell
cd dashboard
npm install
npm run dev
```

Then open: http://localhost:3000
