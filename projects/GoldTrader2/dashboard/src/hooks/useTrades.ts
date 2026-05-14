import { useEffect, useState, useCallback } from 'react'
import { supabase } from '../lib/supabase'
import { Database } from '../lib/database.types'

type Trade = Database['public']['Tables']['trade_history']['Row']

export function useTrades(botId: string = 'gold_trader_01', limit: number = 20) {
  const [trades, setTrades] = useState<Trade[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const fetchTrades = useCallback(async () => {
    try {
      const { data, error } = await supabase
        .from('trade_history')
        .select('*')
        .eq('bot_id', botId)
        .order('close_time', { ascending: false })
        .limit(limit)

      if (error) throw error
      setTrades(data || [])
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch trades')
    } finally {
      setLoading(false)
    }
  }, [botId, limit])

  useEffect(() => {
    fetchTrades()

    // Subscribe to realtime updates for new trades
    const channel = supabase
      .channel(`trades:${botId}`)
      .on(
        'postgres_changes',
        {
          event: 'INSERT',
          schema: 'public',
          table: 'trade_history',
          filter: `bot_id=eq.${botId}`,
        },
        (payload) => {
          console.log('Received new trade', payload.new)
          setTrades((prev) => [payload.new as Trade, ...prev].slice(0, limit))
        }
      )
      .subscribe()

    // Fallback polling every 30s
    const pollInterval = setInterval(() => {
      fetchTrades()
    }, 30000)

    return () => {
      supabase.removeChannel(channel)
      clearInterval(pollInterval)
    }
  }, [botId, limit, fetchTrades])

  return { trades, loading, error }
}
