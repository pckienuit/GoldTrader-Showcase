import { useEffect, useState } from 'react'
import { supabase } from '../lib/supabase'
import { Database } from '../lib/database.types'

type Alert = Database['public']['Tables']['alerts']['Row']

export function useAlerts(botId: string = 'gold_trader_01', limit: number = 10) {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    // Initial fetch
    const fetchAlerts = async () => {
      try {
        const { data, error } = await supabase
          .from('alerts')
          .select('*')
          .eq('bot_id', botId)
          .order('created_at', { ascending: false })
          .limit(limit)

        if (error) throw error
        setAlerts(data || [])
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to fetch alerts')
      } finally {
        setLoading(false)
      }
    }

    fetchAlerts()

    // Subscribe to realtime updates
    const channel = supabase
      .channel(`alerts:${botId}`)
      .on(
        'postgres_changes',
        {
          event: 'INSERT',
          schema: 'public',
          table: 'alerts',
          filter: `bot_id=eq.${botId}`,
        },
        (payload) => {
          setAlerts((prev) => [payload.new as Alert, ...prev].slice(0, limit))
        }
      )
      .subscribe()

    return () => {
      supabase.removeChannel(channel)
    }
  }, [botId, limit])

  return { alerts, loading, error }
}
