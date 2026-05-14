export type Json =
  | string
  | number
  | boolean
  | null
  | { [key: string]: Json | undefined }
  | Json[]

export interface Database {
  public: {
    Tables: {
      bot_status: {
        Row: {
          bot_id: string
          status: string
          balance: number | null
          equity: number | null
          profit: number | null
          open_positions_count: number | null
          daily_trades: number | null
          daily_profit: number | null
          regime: string | null
          trend_direction: string | null
          current_session: string | null
          last_price: number | null
          iteration: number | null
          error_message: string | null
          last_heartbeat: string | null
          created_at: string | null
        }
        Insert: {
          bot_id: string
          status: string
          balance?: number | null
          equity?: number | null
          profit?: number | null
          open_positions_count?: number | null
          daily_trades?: number | null
          daily_profit?: number | null
          regime?: string | null
          trend_direction?: string | null
          current_session?: string | null
          last_price?: number | null
          iteration?: number | null
          error_message?: string | null
          last_heartbeat?: string | null
          created_at?: string | null
        }
        Update: {
          bot_id?: string
          status?: string
          balance?: number | null
          equity?: number | null
          profit?: number | null
          open_positions_count?: number | null
          daily_trades?: number | null
          daily_profit?: number | null
          regime?: string | null
          trend_direction?: string | null
          current_session?: string | null
          last_price?: number | null
          iteration?: number | null
          error_message?: string | null
          last_heartbeat?: string | null
          created_at?: string | null
        }
      }
      open_positions: {
        Row: {
          id: number
          bot_id: string
          ticket: number
          symbol: string
          type: string
          volume: number | null
          entry_price: number | null
          current_price: number | null
          sl: number | null
          tp: number | null
          profit: number | null
          profit_pips: number | null
          comment: string | null
          open_time: string | null
          last_update: string | null
        }
        Insert: {
          id?: number
          bot_id: string
          ticket: number
          symbol: string
          type: string
          volume?: number | null
          entry_price?: number | null
          current_price?: number | null
          sl?: number | null
          tp?: number | null
          profit?: number | null
          profit_pips?: number | null
          comment?: string | null
          open_time?: string | null
          last_update?: string | null
        }
        Update: {
          id?: number
          bot_id?: string
          ticket?: number
          symbol?: string
          type?: string
          volume?: number | null
          entry_price?: number | null
          current_price?: number | null
          sl?: number | null
          tp?: number | null
          profit?: number | null
          profit_pips?: number | null
          comment?: string | null
          open_time?: string | null
          last_update?: string | null
        }
      }
      trade_history: {
        Row: {
          id: number
          bot_id: string
          ticket: number
          symbol: string
          type: string
          volume: number | null
          entry_price: number | null
          exit_price: number | null
          sl: number | null
          tp: number | null
          profit_usd: number | null
          profit_pips: number | null
          outcome: string | null
          trade_type: string | null
          regime: string | null
          session: string | null
          comment: string | null
          magic: number | null
          open_time: string | null
          close_time: string | null
          hold_time_minutes: number | null
          logged_at: string | null
        }
        Insert: {
          id?: number
          bot_id: string
          ticket: number
          symbol: string
          type: string
          volume?: number | null
          entry_price?: number | null
          exit_price?: number | null
          sl?: number | null
          tp?: number | null
          profit_usd?: number | null
          profit_pips?: number | null
          outcome?: string | null
          trade_type?: string | null
          regime?: string | null
          session?: string | null
          comment?: string | null
          magic?: number | null
          open_time?: string | null
          close_time?: string | null
          hold_time_minutes?: number | null
          logged_at?: string | null
        }
        Update: {
          id?: number
          bot_id?: string
          ticket?: number
          symbol?: string
          type?: string
          volume?: number | null
          entry_price?: number | null
          exit_price?: number | null
          sl?: number | null
          tp?: number | null
          profit_usd?: number | null
          profit_pips?: number | null
          outcome?: string | null
          trade_type?: string | null
          regime?: string | null
          session?: string | null
          comment?: string | null
          magic?: number | null
          open_time?: string | null
          close_time?: string | null
          hold_time_minutes?: number | null
          logged_at?: string | null
        }
      }
      daily_summary: {
        Row: {
          id: number
          bot_id: string
          date: string
          total_trades: number | null
          wins: number | null
          losses: number | null
          breakeven: number | null
          total_profit_usd: number | null
          total_profit_pips: number | null
          win_rate: number | null
          avg_win_usd: number | null
          avg_loss_usd: number | null
          max_win_usd: number | null
          max_loss_usd: number | null
          updated_at: string | null
        }
        Insert: {
          id?: number
          bot_id: string
          date: string
          total_trades?: number | null
          wins?: number | null
          losses?: number | null
          breakeven?: number | null
          total_profit_usd?: number | null
          total_profit_pips?: number | null
          win_rate?: number | null
          avg_win_usd?: number | null
          avg_loss_usd?: number | null
          max_win_usd?: number | null
          max_loss_usd?: number | null
          updated_at?: string | null
        }
        Update: {
          id?: number
          bot_id?: string
          date?: string
          total_trades?: number | null
          wins?: number | null
          losses?: number | null
          breakeven?: number | null
          total_profit_usd?: number | null
          total_profit_pips?: number | null
          win_rate?: number | null
          avg_win_usd?: number | null
          avg_loss_usd?: number | null
          max_win_usd?: number | null
          max_loss_usd?: number | null
          updated_at?: string | null
        }
      }
      alerts: {
        Row: {
          id: number
          bot_id: string
          level: string
          category: string
          message: string
          metadata: Json | null
          is_read: boolean | null
          created_at: string | null
        }
        Insert: {
          id?: number
          bot_id: string
          level: string
          category: string
          message: string
          metadata?: Json | null
          is_read?: boolean | null
          created_at?: string | null
        }
        Update: {
          id?: number
          bot_id?: string
          level?: string
          category?: string
          message?: string
          metadata?: Json | null
          is_read?: boolean | null
          created_at?: string | null
        }
      }
    }
  }
}
