import { Activity, TrendingUp, TrendingDown } from 'lucide-react'
import { formatDistanceToNow } from 'date-fns'
import { Database } from '../lib/database.types'

type BotStatus = Database['public']['Tables']['bot_status']['Row']

interface StatusCardProps {
  status: BotStatus | null
  loading: boolean
}

export function StatusCard({ status, loading }: StatusCardProps) {
  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6 animate-pulse">
        <div className="h-6 bg-gray-200 rounded w-1/3 mb-4"></div>
        <div className="h-4 bg-gray-200 rounded w-1/2"></div>
      </div>
    )
  }

  if (!status) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <p className="text-gray-500">No bot status available</p>
      </div>
    )
  }

  const isRunning = status.status === 'running'
  const isError = status.status === 'error'
  const lastHeartbeat = status.last_heartbeat
    ? formatDistanceToNow(new Date(status.last_heartbeat), { addSuffix: true })
    : 'Never'

  return (
    <div className="bg-white rounded-lg shadow-lg p-4 sm:p-6">
      <div className="flex items-start justify-between mb-4 gap-2 flex-wrap">
        <div className="min-w-0 flex-1">
          <h2 className="text-xl sm:text-2xl font-bold text-gray-900 truncate">{status.bot_id}</h2>
          <p className="text-xs sm:text-sm text-gray-500">Updated {lastHeartbeat}</p>
        </div>
        <div
          className={`flex items-center gap-2 px-2.5 sm:px-3 py-1.5 sm:py-1 rounded-full text-xs sm:text-sm font-medium min-h-[44px] sm:min-h-0 ${
            isRunning
              ? 'bg-green-100 text-green-800'
              : isError
              ? 'bg-red-100 text-red-800'
              : 'bg-gray-100 text-gray-800'
          }`}
        >
          <Activity className="w-4 h-4" />
          {status.status.toUpperCase()}
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
        <div>
          <p className="text-xs text-gray-500 uppercase">Balance</p>
          <p className="text-base sm:text-lg font-semibold text-gray-900">${status.balance?.toFixed(2) || '0.00'}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500 uppercase">Equity</p>
          <p className="text-base sm:text-lg font-semibold text-gray-900">${status.equity?.toFixed(2) || '0.00'}</p>
        </div>
        <div>
          <p className="text-xs text-gray-500 uppercase">Daily P/L</p>
          <p
            className={`text-base sm:text-lg font-semibold flex items-center gap-1 ${
              (status.daily_profit || 0) >= 0 ? 'text-green-600' : 'text-red-600'
            }`}
          >
            {(status.daily_profit || 0) >= 0 ? (
              <TrendingUp className="w-4 h-4" />
            ) : (
              <TrendingDown className="w-4 h-4" />
            )}
            ${status.daily_profit?.toFixed(2) || '0.00'}
          </p>
        </div>
        <div>
          <p className="text-xs text-gray-500 uppercase">Open Positions</p>
          <p className="text-base sm:text-lg font-semibold text-gray-900">{status.open_positions_count || 0}</p>
        </div>
      </div>

      <div className="mt-4 pt-4 border-t border-gray-200 grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4 text-sm">
        <div className="min-w-0">
          <p className="text-gray-500 text-xs sm:text-sm">Regime</p>
          <p className="font-medium text-gray-900 truncate">{status.regime || 'N/A'}</p>
        </div>
        <div className="min-w-0">
          <p className="text-gray-500 text-xs sm:text-sm">Trend</p>
          <p className="font-medium text-gray-900 truncate">{status.trend_direction || 'N/A'}</p>
        </div>
        <div className="min-w-0">
          <p className="text-gray-500 text-xs sm:text-sm">Session</p>
          <p className="font-medium text-gray-900 truncate">{status.current_session || 'N/A'}</p>
        </div>
        <div className="min-w-0">
          <p className="text-gray-500 text-xs sm:text-sm">Last Price</p>
          <p className="font-medium text-gray-900 truncate">${status.last_price?.toFixed(2) || 'N/A'}</p>
        </div>
      </div>

      {status.error_message && (
        <div className="mt-4 p-3 bg-red-50 border border-red-200 rounded-md">
          <p className="text-sm text-red-800 break-words">{status.error_message}</p>
        </div>
      )}
    </div>
  )
}
