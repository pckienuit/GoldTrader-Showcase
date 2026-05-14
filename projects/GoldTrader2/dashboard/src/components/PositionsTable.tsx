import { Database } from '../lib/database.types'

type Position = Database['public']['Tables']['open_positions']['Row']

interface PositionsTableProps {
  positions: Position[]
  loading: boolean
}

export function PositionsTable({ positions, loading }: PositionsTableProps) {
  if (loading) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold mb-4">Open Positions</h3>
        <div className="animate-pulse space-y-3">
          {[...Array(3)].map((_, i) => (
            <div key={i} className="h-12 bg-gray-200 rounded"></div>
          ))}
        </div>
      </div>
    )
  }

  if (positions.length === 0) {
    return (
      <div className="bg-white rounded-lg shadow p-6">
        <h3 className="text-lg font-semibold mb-4">Open Positions</h3>
        <p className="text-gray-500 text-center py-8">No open positions</p>
      </div>
    )
  }

  return (
    <div className="bg-white rounded-lg shadow overflow-hidden">
      <div className="p-4 sm:p-6 border-b border-gray-200">
        <h3 className="text-lg font-semibold">Open Positions ({positions.length})</h3>
      </div>
      
      {/* Mobile Card View */}
      <div className="block lg:hidden divide-y divide-gray-200">
        {positions.map((position) => {
          const profitColor = (position.profit || 0) >= 0 ? 'text-green-600' : 'text-red-600'
          const profitBg = (position.profit || 0) >= 0 ? 'bg-green-50' : 'bg-red-50'
          
          return (
            <div key={position.id} className="p-4 hover:bg-gray-50 active:bg-gray-100">
              <div className="flex items-start justify-between mb-3">
                <div className="flex items-center gap-2">
                  <span
                    className={`px-2.5 py-1 text-xs font-semibold rounded-full min-h-[32px] flex items-center ${
                      position.type === 'BUY' ? 'bg-blue-100 text-blue-800' : 'bg-orange-100 text-orange-800'
                    }`}
                  >
                    {position.type}
                  </span>
                  <span className="text-sm font-medium text-gray-900">#{position.ticket}</span>
                </div>
                <div className={`px-3 py-1.5 rounded-lg ${profitBg}`}>
                  <p className={`text-base font-bold ${profitColor}`}>
                    ${position.profit?.toFixed(2)}
                  </p>
                  <p className={`text-xs ${profitColor}`}>
                    {position.profit_pips?.toFixed(1)}p
                  </p>
                </div>
              </div>
              
              <div className="grid grid-cols-2 gap-2 text-sm">
                <div>
                  <p className="text-gray-500 text-xs">Volume</p>
                  <p className="font-medium text-gray-900">{position.volume}</p>
                </div>
                <div>
                  <p className="text-gray-500 text-xs">Entry</p>
                  <p className="font-medium text-gray-900">{position.entry_price?.toFixed(2)}</p>
                </div>
                <div>
                  <p className="text-gray-500 text-xs">Current</p>
                  <p className="font-medium text-gray-900">{position.current_price?.toFixed(2)}</p>
                </div>
                <div>
                  <p className="text-gray-500 text-xs">SL / TP</p>
                  <p className="font-medium text-gray-900 text-xs">
                    {position.sl?.toFixed(2)} / {position.tp?.toFixed(2)}
                  </p>
                </div>
              </div>
              
              {position.comment && (
                <div className="mt-2 pt-2 border-t border-gray-100">
                  <p className="text-xs text-gray-500 truncate">{position.comment}</p>
                </div>
              )}
            </div>
          )
        })}
      </div>
      
      {/* Desktop Table View */}
      <div className="hidden lg:block overflow-x-auto">
        <table className="w-full">
          <thead className="bg-gray-50">
            <tr>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Ticket</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Type</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Volume</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Entry</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Current</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">SL/TP</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">P/L</th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Comment</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {positions.map((position) => {
              const profitColor = (position.profit || 0) >= 0 ? 'text-green-600' : 'text-red-600'
              return (
                <tr key={position.id} className="hover:bg-gray-50">
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                    {position.ticket}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span
                      className={`px-2 py-1 text-xs font-semibold rounded-full ${
                        position.type === 'BUY' ? 'bg-blue-100 text-blue-800' : 'bg-orange-100 text-orange-800'
                      }`}
                    >
                      {position.type}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">{position.volume}</td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">
                    {position.entry_price?.toFixed(2)}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">
                    {position.current_price?.toFixed(2)}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                    {position.sl?.toFixed(2)} / {position.tp?.toFixed(2)}
                  </td>
                  <td className={`px-6 py-4 whitespace-nowrap text-sm font-semibold ${profitColor}`}>
                    ${position.profit?.toFixed(2)} ({position.profit_pips?.toFixed(1)}p)
                  </td>
                  <td className="px-6 py-4 text-sm text-gray-500 max-w-xs truncate">{position.comment}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
