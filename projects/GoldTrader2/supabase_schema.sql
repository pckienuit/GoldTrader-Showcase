-- ========================================
-- Supabase Database Schema for GoldTrader2
-- ========================================
-- Run this SQL in Supabase SQL Editor to create all required tables
-- Dashboard: https://supabase.com/dashboard/project/qqiaeobugsfuthccgvhf/sql

-- Bot Status Table (Real-time bot monitoring)
CREATE TABLE IF NOT EXISTS bot_status (
  bot_id TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  balance NUMERIC(15,2),
  equity NUMERIC(15,2),
  profit NUMERIC(15,2),
  open_positions_count INTEGER,
  daily_trades INTEGER,
  daily_profit NUMERIC(15,2),
  regime TEXT,
  trend_direction TEXT,
  current_session TEXT,
  last_price NUMERIC(15,2),
  iteration INTEGER,
  error_message TEXT,
  last_heartbeat TIMESTAMPTZ,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Open Positions Table (Current open positions)
CREATE TABLE IF NOT EXISTS open_positions (
  id BIGSERIAL PRIMARY KEY,
  bot_id TEXT NOT NULL,
  ticket BIGINT NOT NULL,
  symbol TEXT NOT NULL,
  type TEXT NOT NULL,
  volume NUMERIC(10,2),
  entry_price NUMERIC(15,2),
  current_price NUMERIC(15,2),
  sl NUMERIC(15,2),
  tp NUMERIC(15,2),
  profit NUMERIC(15,2),
  profit_pips NUMERIC(15,2),
  comment TEXT,
  open_time TIMESTAMPTZ,
  last_update TIMESTAMPTZ DEFAULT NOW()
);

-- Trade History Table (Closed trades)
CREATE TABLE IF NOT EXISTS trade_history (
  id BIGSERIAL PRIMARY KEY,
  bot_id TEXT NOT NULL,
  ticket BIGINT NOT NULL,
  symbol TEXT NOT NULL,
  type TEXT NOT NULL,
  volume NUMERIC(10,2),
  entry_price NUMERIC(15,2),
  exit_price NUMERIC(15,2),
  sl NUMERIC(15,2),
  tp NUMERIC(15,2),
  profit_usd NUMERIC(15,2),
  profit_pips NUMERIC(15,2),
  outcome TEXT,
  trade_type TEXT,
  regime TEXT,
  session TEXT,
  comment TEXT,
  magic BIGINT,
  open_time TIMESTAMPTZ,
  close_time TIMESTAMPTZ,
  hold_time_minutes NUMERIC(15,2),
  logged_at TIMESTAMPTZ DEFAULT NOW(),
  UNIQUE(bot_id, ticket)
);

-- Daily Summary Table (Daily statistics)
CREATE TABLE IF NOT EXISTS daily_summary (
  id BIGSERIAL PRIMARY KEY,
  bot_id TEXT NOT NULL,
  date DATE NOT NULL,
  total_trades INTEGER,
  wins INTEGER,
  losses INTEGER,
  breakeven INTEGER,
  total_profit_usd NUMERIC(15,2),
  total_profit_pips NUMERIC(15,2),
  win_rate NUMERIC(5,2),
  avg_win_usd NUMERIC(15,2),
  avg_loss_usd NUMERIC(15,2),
  max_win_usd NUMERIC(15,2),
  max_loss_usd NUMERIC(15,2),
  updated_at TIMESTAMPTZ DEFAULT NOW(),
  UNIQUE(bot_id, date)
);

-- Alerts Table (System alerts and notifications)
CREATE TABLE IF NOT EXISTS alerts (
  id BIGSERIAL PRIMARY KEY,
  bot_id TEXT NOT NULL,
  level TEXT NOT NULL,
  category TEXT NOT NULL,
  message TEXT NOT NULL,
  metadata JSONB,
  is_read BOOLEAN DEFAULT FALSE,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ========================================
-- Row Level Security (RLS)
-- ========================================
ALTER TABLE bot_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE open_positions ENABLE ROW LEVEL SECURITY;
ALTER TABLE trade_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE daily_summary ENABLE ROW LEVEL SECURITY;
ALTER TABLE alerts ENABLE ROW LEVEL SECURITY;

-- ========================================
-- RLS Policies (Allow anonymous access for demo)
-- WARNING: For production, replace with proper authentication!
-- ========================================
CREATE POLICY "Allow all for anon" ON bot_status FOR ALL USING (true);
CREATE POLICY "Allow all for anon" ON open_positions FOR ALL USING (true);
CREATE POLICY "Allow all for anon" ON trade_history FOR ALL USING (true);
CREATE POLICY "Allow all for anon" ON daily_summary FOR ALL USING (true);
CREATE POLICY "Allow all for anon" ON alerts FOR ALL USING (true);

-- ========================================
-- Indexes for Performance
-- ========================================
CREATE INDEX IF NOT EXISTS idx_open_positions_bot_id ON open_positions(bot_id);
CREATE INDEX IF NOT EXISTS idx_trade_history_bot_id ON trade_history(bot_id);
CREATE INDEX IF NOT EXISTS idx_trade_history_close_time ON trade_history(close_time DESC);
CREATE INDEX IF NOT EXISTS idx_daily_summary_bot_date ON daily_summary(bot_id, date);
CREATE INDEX IF NOT EXISTS idx_alerts_bot_created ON alerts(bot_id, created_at DESC);

-- ========================================
-- ENABLE REALTIME (CRITICAL for dashboard!)
-- ========================================
-- Without this, Supabase will NOT broadcast changes via WebSocket
-- Dashboard hooks rely on postgres_changes events
ALTER PUBLICATION supabase_realtime ADD TABLE bot_status;
ALTER PUBLICATION supabase_realtime ADD TABLE open_positions;
ALTER PUBLICATION supabase_realtime ADD TABLE trade_history;
ALTER PUBLICATION supabase_realtime ADD TABLE daily_summary;
ALTER PUBLICATION supabase_realtime ADD TABLE alerts;

-- ========================================
-- Verification Query
-- ========================================
-- Run this after creating tables to verify:
-- SELECT table_name FROM information_schema.tables 
-- WHERE table_schema = 'public' 
-- AND table_name IN ('bot_status', 'open_positions', 'trade_history', 'daily_summary', 'alerts', 'agent_status');
-- 
-- NOTE: Run add_agent_status_table.sql to create the agent_status table for
-- syncing AgentOrchestrator (Phase 5) state to the dashboard.
