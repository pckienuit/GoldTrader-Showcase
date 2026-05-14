// Extended types for dashboard with decision metrics
import type { Database } from '../lib/database.types'

type BotStatusRow = Database['public']['Tables']['bot_status']['Row']

export interface MLParams {
  regime: string
  predicted_atr: number
  grid_step_pips: number
  tp_pips: number
  should_pause: boolean
  use_trend_following: boolean
  counter_trend_allowed: boolean
  max_positions: number
}

export interface AdaptiveParams {
  grid_step_multiplier: number
  tp_multiplier: number
  risk_multiplier: number
  max_positions: number
  dangerous_hours: number[]
  adaptive_rsi_oversold: number
  adaptive_rsi_overbought: number
  adaptive_zscore_threshold: number
  trendfollow_enabled: boolean
  trendfollow_adx_min: number
  grid_enabled: boolean
  grid_sell_disabled: boolean
  [key: string]: any
}

export interface Filters {
  rsi: number
  adx: number
  atr: number
  bb_width: number
  bb_upper: number
  bb_lower: number
  bb_squeeze: boolean
  z_score: number
  ema_fast: number
  ema_medium: number
  ema_200: number
  ema_separation: number
  momentum: number
  price: number
}

// Extend bot status with decision metrics
export type BotStatusExtended = BotStatusRow & {
  ml_params?: MLParams | null
  adaptive_params?: AdaptiveParams | null
  filters?: Filters | null
}
