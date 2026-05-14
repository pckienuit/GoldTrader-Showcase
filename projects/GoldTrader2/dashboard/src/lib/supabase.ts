import { createClient } from '@supabase/supabase-js'
import { Database } from './database.types'

const supabaseUrl = import.meta.env.VITE_SUPABASE_URL || 'https://qqiaeobugsfuthccgvhf.supabase.co'
const supabaseAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY || 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InFxaWFlb2J1Z3NmdXRoY2NndmhmIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzA1NTM0MjEsImV4cCI6MjA4NjEyOTQyMX0.D9KMPcv1yROs3fwDz793hH3Z_Pq8kCojCfEmh78iqCk'

export const supabase = createClient<Database>(supabaseUrl, supabaseAnonKey, {
  realtime: {
    params: {
      eventsPerSecond: 10,
    },
  },
})
