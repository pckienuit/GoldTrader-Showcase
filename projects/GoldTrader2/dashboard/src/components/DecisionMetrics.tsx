import { BotStatusExtended } from '../types'

interface DecisionMetricsProps {
  status: BotStatusExtended | null
}

function fmt(v: any, decimals: number = 2): string {
  if (v == null || typeof v !== 'number' || isNaN(v)) return 'N/A'
  return v.toFixed(decimals)
}

function hasKeys(obj: any): boolean {
  return obj != null && typeof obj === 'object' && Object.keys(obj).length > 0
}

export function DecisionMetrics({ status }: DecisionMetricsProps) {
  if (!status) {
    return (
      <div className="bg-gray-800 rounded-lg p-6">
        <h2 className="text-xl font-bold text-white mb-4">Decision Metrics</h2>
        <p className="text-gray-400">No metrics available</p>
      </div>
    )
  }

  const ml = hasKeys(status.ml_params) ? status.ml_params : null
  const ap = hasKeys(status.adaptive_params) ? status.adaptive_params : null
  const fi = hasKeys(status.filters) ? status.filters : null

  if (!ml && !ap && !fi) {
    return (
      <div className="bg-gray-800 rounded-lg p-6">
        <h2 className="text-xl font-bold text-white mb-4">Decision Metrics</h2>
        <p className="text-gray-400">Waiting for bot to sync decision data...</p>
      </div>
    )
  }

  return (
    <div className="space-y-4 sm:space-y-6">
      {/* ML Parameters Card */}
      {ml && (
        <div className="bg-gradient-to-br from-blue-900 to-blue-800 rounded-lg p-4 sm:p-6 border border-blue-700">
          <h2 className="text-lg sm:text-xl font-bold text-white mb-3 sm:mb-4 flex items-center">
            <span className="mr-2">🤖</span>
            ML Model Parameters
          </h2>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <MetricItem label="Regime" value={ml.regime || 'N/A'} highlight />
            <MetricItem label="Predicted ATR" value={fmt(ml.predicted_atr, 4)} />
            <MetricItem label="Grid Step" value={ml.grid_step_pips != null ? `${fmt(ml.grid_step_pips, 1)} pips` : 'N/A'} />
            <MetricItem label="Take Profit" value={ml.tp_pips != null ? `${fmt(ml.tp_pips, 1)} pips` : 'N/A'} />
            <MetricItem label="Max Positions" value={ml.max_positions ?? 'N/A'} />
            <MetricItem 
              label="Trend Following" 
              value={ml.use_trend_following ? '✓ ON' : '✗ OFF'} 
              valueColor={ml.use_trend_following ? 'text-green-400' : 'text-gray-400'}
            />
            <MetricItem 
              label="Counter Trend" 
              value={ml.counter_trend_allowed ? '✓ Allowed' : '✗ Blocked'} 
              valueColor={ml.counter_trend_allowed ? 'text-green-400' : 'text-red-400'}
            />
            <MetricItem 
              label="Should Pause" 
              value={ml.should_pause ? '⏸️ YES' : '▶️ NO'} 
              valueColor={ml.should_pause ? 'text-yellow-400' : 'text-green-400'}
            />
          </div>
        </div>
      )}

      {/* Adaptive Parameters Card */}
      {ap && (
        <div className="bg-gradient-to-br from-purple-900 to-purple-800 rounded-lg p-4 sm:p-6 border border-purple-700">
          <h2 className="text-lg sm:text-xl font-bold text-white mb-3 sm:mb-4 flex items-center">
            <span className="mr-2">⚙️</span>
            Adaptive Parameters (Learning Engine)
          </h2>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <MetricItem 
              label="TP Multiplier" 
              value={`${fmt(ap.TP_MULTIPLIER ?? ap.tp_multiplier ?? 1)}x`} 
              valueColor={(ap.TP_MULTIPLIER ?? ap.tp_multiplier ?? 1) > 1 ? 'text-green-400' : 'text-white'}
            />
            <MetricItem 
              label="Risk Multiplier" 
              value={`${fmt(ap.RISK_MULTIPLIER ?? ap.risk_multiplier ?? 1)}x`} 
              valueColor={(ap.RISK_MULTIPLIER ?? ap.risk_multiplier ?? 1) < 1 ? 'text-yellow-400' : 'text-white'}
            />
            <MetricItem label="Max Grid Pos" value={ap.MAX_GRID_POSITIONS ?? ap.max_positions ?? 'N/A'} />
            <MetricItem label="Max TF Pos" value={ap.MAX_TREND_FOLLOW_POSITIONS ?? 'N/A'} />
            
            {(() => {
              const dh = ap.DANGEROUS_HOURS ?? ap.dangerous_hours
              return Array.isArray(dh) && dh.length > 0 ? (
                <div className="col-span-2 lg:col-span-2">
                  <MetricItem 
                    label="⚠️ Dangerous Hours" 
                    value={dh.join(', ')} 
                    valueColor="text-red-400"
                  />
                </div>
              ) : null
            })()}
            
            <MetricItem label="RSI Oversold" value={ap.ADAPTIVE_RSI_OVERSOLD ?? ap.adaptive_rsi_oversold ?? 'N/A'} />
            <MetricItem label="RSI Overbought" value={ap.ADAPTIVE_RSI_OVERBOUGHT ?? ap.adaptive_rsi_overbought ?? 'N/A'} />
            <MetricItem label="Z-Score Threshold" value={fmt(ap.ADAPTIVE_ZSCORE_THRESHOLD ?? ap.adaptive_zscore_threshold, 1)} />
            
            <MetricItem 
              label="Grid Mode" 
              value={(ap.GRID_ENABLED ?? ap.grid_enabled) ? '✓ ON' : '✗ OFF'} 
              valueColor={(ap.GRID_ENABLED ?? ap.grid_enabled) ? 'text-green-400' : 'text-gray-400'}
            />
            <MetricItem 
              label="TF Mode" 
              value={(ap.TREND_FOLLOW_ENABLED ?? ap.trendfollow_enabled) ? '✓ ON' : '✗ OFF'} 
              valueColor={(ap.TREND_FOLLOW_ENABLED ?? ap.trendfollow_enabled) ? 'text-green-400' : 'text-gray-400'}
            />
            <MetricItem label="TF ADX Min" value={ap.TF_ADX_MIN_THRESHOLD ?? ap.trendfollow_adx_min ?? 'N/A'} />
            <MetricItem 
              label="EU/US Lot" 
              value={`${fmt(ap.SESSION_EU_US_OVERLAP_LOT_MULTIPLIER ?? 1)}x`} 
            />
            <MetricItem 
              label="US Lot" 
              value={`${fmt(ap.SESSION_US_LOT_MULTIPLIER ?? 1)}x`} 
            />
          </div>

          {/* Learning Engine Performance Metrics */}
          {ap._performance && (
            <>
              <div className="mt-6 mb-3 border-t border-purple-600 pt-4">
                <h3 className="text-md font-semibold text-white mb-3 flex items-center">
                  <span className="mr-2">📊</span>
                  Performance Analysis (Learning Data)
                </h3>
              </div>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
                <MetricItem 
                  label="Total Trades" 
                  value={ap._performance.total_trades ?? 'N/A'} 
                  highlight
                  valueColor="text-cyan-400"
                />
                <MetricItem 
                  label="Total P/L" 
                  value={`$${fmt(ap._performance.total_profit ?? 0)}`}
                  valueColor={(ap._performance.total_profit ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
                <MetricItem 
                  label="Balance P/L" 
                  value={`$${fmt(ap._performance.balance_profit ?? 0)}`}
                  valueColor={(ap._performance.balance_profit ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
                <MetricItem 
                  label="Balance %" 
                  value={`${fmt(ap._performance.balance_profit_pct ?? 0, 1)}%`}
                  valueColor={(ap._performance.balance_profit_pct ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
                
                <MetricItem 
                  label="Overall Win Rate" 
                  value={`${fmt(ap._performance.overall_win_rate ?? 0, 1)}%`}
                  valueColor={
                    (ap._performance.overall_win_rate ?? 0) >= 50 ? 'text-green-400' : 
                    (ap._performance.overall_win_rate ?? 0) >= 40 ? 'text-yellow-400' : 
                    'text-red-400'
                  }
                />
                <MetricItem 
                  label="TF Win Rate" 
                  value={`${fmt(ap._performance.tf_win_rate ?? 0, 1)}%`}
                  valueColor={
                    (ap._performance.tf_win_rate ?? 0) >= 50 ? 'text-green-400' : 
                    (ap._performance.tf_win_rate ?? 0) >= 40 ? 'text-yellow-400' : 
                    'text-red-400'
                  }
                />
                <MetricItem 
                  label="Grid Win Rate" 
                  value={`${fmt(ap._performance.grid_win_rate ?? 0, 1)}%`}
                  valueColor={
                    (ap._performance.grid_win_rate ?? 0) >= 50 ? 'text-green-400' : 
                    (ap._performance.grid_win_rate ?? 0) >= 40 ? 'text-yellow-400' : 
                    'text-red-400'
                  }
                />
                <MetricItem 
                  label="Profit Factor" 
                  value={fmt(ap._performance.profit_factor ?? 1, 2)}
                  valueColor={
                    (ap._performance.profit_factor ?? 1) >= 1.5 ? 'text-green-400' : 
                    (ap._performance.profit_factor ?? 1) >= 1.0 ? 'text-yellow-400' : 
                    'text-red-400'
                  }
                />
                
                <MetricItem 
                  label="TF Profit" 
                  value={`$${fmt(ap._performance.tf_profit ?? 0)}`}
                  valueColor={(ap._performance.tf_profit ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
                <MetricItem 
                  label="Grid Profit" 
                  value={`$${fmt(ap._performance.grid_profit ?? 0)}`}
                  valueColor={(ap._performance.grid_profit ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
                <MetricItem 
                  label="Buy Win Rate" 
                  value={`${fmt(ap._performance.buy_win_rate ?? 0, 1)}%`}
                />
                <MetricItem 
                  label="Sell Win Rate" 
                  value={`${fmt(ap._performance.sell_win_rate ?? 0, 1)}%`}
                />

                <MetricItem 
                  label="Avg Win (pips)" 
                  value={fmt(ap._performance.avg_win_pips ?? 0, 1)}
                  valueColor="text-green-300"
                />
                <MetricItem 
                  label="Avg Loss (pips)" 
                  value={fmt(ap._performance.avg_loss_pips ?? 0, 1)}
                  valueColor="text-red-300"
                />
                <MetricItem 
                  label="Recent P/L" 
                  value={`$${fmt(ap._performance.recent_pnl ?? 0)}`}
                  valueColor={(ap._performance.recent_pnl ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
                />
              </div>

              {/* Regime Performance Breakdown */}
              {ap._performance.regimes && Object.keys(ap._performance.regimes).length > 0 && (
                <>
                  <div className="mt-6 mb-3 border-t border-purple-600 pt-4">
                    <h3 className="text-md font-semibold text-white mb-3 flex items-center">
                      <span className="mr-2">🎯</span>
                      Performance by Regime
                    </h3>
                  </div>
                  <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
                    {Object.entries(ap._performance.regimes).map(([regime, data]: [string, any]) => (
                      <div key={regime} className="bg-purple-950/50 rounded p-3 border border-purple-700/50">
                        <div className="text-purple-300 text-xs font-semibold mb-2">
                          {regime.replace('_', ' ')}
                        </div>
                        <div className="space-y-1">
                          <div className="flex justify-between text-xs">
                            <span className="text-gray-400">Trades:</span>
                            <span className="text-white font-mono">{data.count ?? 0}</span>
                          </div>
                          <div className="flex justify-between text-xs">
                            <span className="text-gray-400">P/L:</span>
                            <span className={`font-mono ${(data.profit ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}`}>
                              ${fmt(data.profit ?? 0)}
                            </span>
                          </div>
                          <div className="flex justify-between text-xs">
                            <span className="text-gray-400">WR:</span>
                            <span className={`font-mono ${
                              (data.win_rate ?? 0) >= 50 ? 'text-green-400' : 
                              (data.win_rate ?? 0) >= 40 ? 'text-yellow-400' : 
                              'text-red-400'
                            }`}>
                              {fmt(data.win_rate ?? 0, 1)}%
                            </span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}

      {/* Current Market Filters Card */}
      {fi && (
        <div className="bg-gradient-to-br from-green-900 to-green-800 rounded-lg p-4 sm:p-6 border border-green-700">
          <h2 className="text-lg sm:text-xl font-bold text-white mb-3 sm:mb-4 flex items-center">
            <span className="mr-2">📊</span>
            Current Market Indicators
          </h2>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <MetricItem 
              label="RSI (14)" 
              value={fmt(fi.rsi)} 
              valueColor={
                (fi.rsi ?? 50) < 30 ? 'text-red-400' : 
                (fi.rsi ?? 50) > 70 ? 'text-green-400' : 
                'text-white'
              }
            />
            <MetricItem 
              label="ADX (14)" 
              value={fmt(fi.adx)} 
              valueColor={(fi.adx ?? 0) > 25 ? 'text-yellow-400' : 'text-gray-300'}
            />
            <MetricItem label="ATR (14)" value={fmt(fi.atr, 4)} />
            <MetricItem 
              label="Z-Score" 
              value={fmt(fi.z_score)} 
              valueColor={
                Math.abs(fi.z_score ?? 0) > 1.5 ? 'text-red-400' : 
                Math.abs(fi.z_score ?? 0) > 1.0 ? 'text-yellow-400' : 
                'text-green-400'
              }
            />
            <MetricItem label="Price" value={fmt(fi.price)} />
            <MetricItem label="EMA 9 (Fast)" value={fmt(fi.ema_fast)} />
            <MetricItem label="EMA 21 (Med)" value={fmt(fi.ema_medium)} />
            <MetricItem label="EMA 200" value={fmt(fi.ema_200)} />
            <MetricItem 
              label="EMA Trend" 
              value={
                fi.ema_fast != null && fi.ema_medium != null
                  ? (fi.ema_fast > fi.ema_medium ? '📈 Bullish' : '📉 Bearish')
                  : 'N/A'
              } 
              valueColor={
                fi.ema_fast != null && fi.ema_medium != null
                  ? (fi.ema_fast > fi.ema_medium ? 'text-green-400' : 'text-red-400')
                  : 'text-gray-400'
              }
            />
            <MetricItem 
              label="EMA Separation" 
              value={`${fmt(fi.ema_separation, 4)}%`} 
              valueColor={(fi.ema_separation ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
            />
            <MetricItem 
              label="Momentum" 
              value={`${fmt(fi.momentum, 4)}%`} 
              valueColor={(fi.momentum ?? 0) > 0 ? 'text-green-400' : 'text-red-400'}
            />
            <MetricItem 
              label="BB Width" 
              value={fmt(fi.bb_width, 4)} 
            />
            <MetricItem 
              label="BB Squeeze" 
              value={fi.bb_squeeze ? '🔴 YES' : '🟢 NO'} 
              valueColor={fi.bb_squeeze ? 'text-red-400' : 'text-green-400'}
            />
            <MetricItem label="BB Upper" value={fmt(fi.bb_upper)} />
            <MetricItem label="BB Lower" value={fmt(fi.bb_lower)} />
          </div>
        </div>
      )}
    </div>
  )
}

interface MetricItemProps {
  label: string
  value: string | number
  highlight?: boolean
  valueColor?: string
}

function MetricItem({ label, value, highlight = false, valueColor = 'text-white' }: MetricItemProps) {
  return (
    <div className={`min-w-0 ${highlight ? 'col-span-2 lg:col-span-2' : ''}`}>
      <div className="text-gray-400 text-xs sm:text-sm mb-1 truncate">{label}</div>
      <div className={`font-mono ${valueColor} text-base sm:text-lg font-semibold truncate`}>
        {value}
      </div>
    </div>
  )
}
