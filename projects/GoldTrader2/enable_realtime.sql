-- ========================================
-- ENABLE REALTIME for GoldTrader2 Tables
-- ========================================
-- RUN THIS IN SUPABASE SQL EDITOR:
-- https://supabase.com/dashboard/project/qqiaeobugsfuthccgvhf/sql
--
-- This is REQUIRED for the dashboard to receive real-time updates!
-- Without this, the dashboard will show data on initial load but
-- will NOT update in real-time.
-- ========================================

-- Enable Realtime for all tables
ALTER PUBLICATION supabase_realtime ADD TABLE bot_status;
ALTER PUBLICATION supabase_realtime ADD TABLE open_positions;
ALTER PUBLICATION supabase_realtime ADD TABLE trade_history;
ALTER PUBLICATION supabase_realtime ADD TABLE daily_summary;
ALTER PUBLICATION supabase_realtime ADD TABLE alerts;

-- Verify Realtime is enabled
SELECT * FROM pg_publication_tables WHERE pubname = 'supabase_realtime';
