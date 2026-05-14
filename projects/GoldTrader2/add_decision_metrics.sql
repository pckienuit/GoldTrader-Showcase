-- ========================================
-- Add Decision Metrics to bot_status table
-- ========================================
-- Run this in Supabase SQL Editor

-- Add JSONB column for ML parameters and decision metrics
ALTER TABLE bot_status 
ADD COLUMN IF NOT EXISTS ml_params JSONB DEFAULT '{}',
ADD COLUMN IF NOT EXISTS adaptive_params JSONB DEFAULT '{}',
ADD COLUMN IF NOT EXISTS filters JSONB DEFAULT '{}';

-- Add comments for documentation
COMMENT ON COLUMN bot_status.ml_params IS 'ML model parameters (regime, predicted_atr, grid_step_pips, tp_pips, etc.)';
COMMENT ON COLUMN bot_status.adaptive_params IS 'Adaptive parameters from learning engine (multipliers, thresholds, danger hours)';
COMMENT ON COLUMN bot_status.filters IS 'Active filters (RSI, ADX, volatility, z-score)';

-- Create index for faster JSON queries
CREATE INDEX IF NOT EXISTS idx_bot_status_ml_params ON bot_status USING GIN (ml_params);
CREATE INDEX IF NOT EXISTS idx_bot_status_adaptive_params ON bot_status USING GIN (adaptive_params);
