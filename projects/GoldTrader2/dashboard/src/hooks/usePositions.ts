import { useEffect, useState, useCallback } from 'react'
import { supabase } from '../lib/supabase'
import { Database } from '../lib/database.types'

type Position = Database['public']['Tables']['open_positions']['Row']

export function usePositions(botId: string = 'gold_trader_01') {
  const [positions, setPositions] = useState<Position[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const fetchPositions = useCallback(async () => {
    try {
      const { data, error } = await supabase
        .from('open_positions')
        .select('*')
        .eq('bot_id', botId)
        .order('open_time', { ascending: false })

      if (error) throw error
      setPositions(data || [])
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch positions')
    } finally {
      setLoading(false)
    }
  }, [botId])

  useEffect(() => {
    fetchPositions()

    // Subscribe to realtime updates
    const channel = supabase
      .channel(`positions:${botId}`)
      .on(
        'postgres_changes',
        {
          event: '*',
          schema: 'public',
          table: 'open_positions',
          filter: `bot_id=eq.${botId}`,
        },
        (payload) => {
          console.log('Received position update', payload.eventType)
          if (payload.eventType === 'INSERT') {
            setPositions((prev) => [payload.new as Position, ...prev])
          } else if (payload.eventType === 'UPDATE') {
            setPositions((prev) =>
              prev.map((p) => (p.id === payload.new.id ? (payload.new as Position) : p))
            )
          } else if (payload.eventType === 'DELETE') {
            setPositions((prev) => prev.filter((p) => p.id !== payload.old.id))
          }
        }
      )
      .subscribe()

    // Fallback polling every 15s
    const pollInterval = setInterval(() => {
      fetchPositions()
    }, 15000)

    return () => {
      supabase.removeChannel(channel)
      clearInterval(pollInterval)
    }
  }, [botId, fetchPositions])

  return { positions, loading, error }
}
