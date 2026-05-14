import { useEffect, useState, useCallback } from 'react'
import { supabase } from '../lib/supabase'
import { BotStatusExtended } from '../types'

export function useBotStatus(botId: string = 'gold_trader_01') {
  const [status, setStatus] = useState<BotStatusExtended | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const fetchStatus = useCallback(async () => {
    try {
      const { data, error } = await supabase
        .from('bot_status')
        .select('*')
        .eq('bot_id', botId)
        .maybeSingle()

      if (error) throw error
      setStatus(data ? (data as BotStatusExtended) : null)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch bot status')
    } finally {
      setLoading(false)
    }
  }, [botId])

  useEffect(() => {
    // Initial fetch
    fetchStatus()

    // Subscribe to realtime updates
    const channel = supabase
      .channel(`bot_status:${botId}`)
      .on(
        'postgres_changes',
        {
          event: '*',
          schema: 'public',
          table: 'bot_status',
          filter: `bot_id=eq.${botId}`,
        },
        (payload) => {
          console.log('Received bot status update', payload.eventType)
          if (payload.eventType === 'UPDATE' || payload.eventType === 'INSERT') {
            setStatus(payload.new as BotStatusExtended)
          }
        }
      )
      .subscribe((status) => {
        console.log('Realtime subscription status:', status)
      })

    // Fallback polling every 15s (in case Realtime is not enabled on table)
    const pollInterval = setInterval(() => {
      fetchStatus()
    }, 15000)

    return () => {
      supabase.removeChannel(channel)
      clearInterval(pollInterval)
    }
  }, [botId, fetchStatus])

  return { status, loading, error }
}
