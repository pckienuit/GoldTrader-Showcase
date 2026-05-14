import { formatDistanceToNow } from "date-fns";
import { CheckCircle, XCircle, MinusCircle } from "lucide-react";
import { Database } from "../lib/database.types";

type Trade = Database["public"]["Tables"]["trade_history"]["Row"];

interface TradeHistoryProps {
    trades: Trade[];
    loading: boolean;
}

export function TradeHistory({ trades, loading }: TradeHistoryProps) {
    if (loading) {
        return (
            <div className="bg-white rounded-lg shadow p-6">
                <h3 className="text-lg font-semibold mb-4">Recent Trades</h3>
                <div className="animate-pulse space-y-3">
                    {[...Array(5)].map((_, i) => (
                        <div key={i} className="h-16 bg-gray-200 rounded"></div>
                    ))}
                </div>
            </div>
        );
    }

    if (trades.length === 0) {
        return (
            <div className="bg-white rounded-lg shadow p-6">
                <h3 className="text-lg font-semibold mb-4">Recent Trades</h3>
                <p className="text-gray-500 text-center py-8">No trades yet</p>
            </div>
        );
    }

    return (
        <div className="bg-white rounded-lg shadow overflow-hidden">
            <div className="p-4 sm:p-6 border-b border-gray-200">
                <h3 className="text-lg font-semibold">
                    Recent Trades ({trades.length})
                </h3>
            </div>

            {/* Mobile Card View */}
            <div className="block lg:hidden divide-y divide-gray-200">
                {trades.map((trade) => {
                    const profitColor =
                        (trade.profit_usd || 0) >= 0
                            ? "text-green-600"
                            : "text-red-600";
                    const profitBg =
                        (trade.profit_usd || 0) >= 0
                            ? "bg-green-50"
                            : "bg-red-50";
                    const OutcomeIcon =
                        trade.outcome === "WIN"
                            ? CheckCircle
                            : trade.outcome === "LOSS"
                              ? XCircle
                              : MinusCircle;
                    const iconColor =
                        trade.outcome === "WIN"
                            ? "text-green-500"
                            : trade.outcome === "LOSS"
                              ? "text-red-500"
                              : "text-gray-500";

                    return (
                        <div
                            key={trade.id}
                            className="p-4 hover:bg-gray-50 active:bg-gray-100"
                        >
                            <div className="flex items-start justify-between mb-3">
                                <div className="flex items-center gap-2 flex-1 min-w-0">
                                    <span
                                        className={`px-2.5 py-1 text-xs font-semibold rounded-full whitespace-nowrap min-h-[32px] flex items-center ${
                                            trade.type === "BUY"
                                                ? "bg-blue-100 text-blue-800"
                                                : "bg-orange-100 text-orange-800"
                                        }`}
                                    >
                                        {trade.type}
                                    </span>
                                    <div className="min-w-0">
                                        <p className="text-sm font-medium text-gray-900">
                                            #{trade.ticket}
                                        </p>
                                        <p className="text-xs text-gray-500 truncate">
                                            {trade.close_time
                                                ? formatDistanceToNow(
                                                      new Date(
                                                          trade.close_time,
                                                      ),
                                                      { addSuffix: true },
                                                  )
                                                : "N/A"}
                                        </p>
                                    </div>
                                </div>
                                <div
                                    className={`px-3 py-1.5 rounded-lg ${profitBg} text-right flex-shrink-0`}
                                >
                                    <p
                                        className={`text-base font-bold ${profitColor}`}
                                    >
                                        ${trade.profit_usd?.toFixed(2)}
                                    </p>
                                    <p className={`text-xs ${profitColor}`}>
                                        {trade.profit_pips?.toFixed(1)}p
                                    </p>
                                </div>
                            </div>

                            <div className="grid grid-cols-2 gap-2 text-sm mb-2">
                                <div>
                                    <p className="text-gray-500 text-xs">
                                        Volume
                                    </p>
                                    <p className="font-medium text-gray-900">
                                        {trade.volume}
                                    </p>
                                </div>
                                <div>
                                    <p className="text-gray-500 text-xs">
                                        Entry → Exit
                                    </p>
                                    <p className="font-medium text-gray-900 text-xs">
                                        {trade.entry_price?.toFixed(2)} →{" "}
                                        {trade.exit_price?.toFixed(2)}
                                    </p>
                                </div>
                            </div>

                            <div className="flex items-center justify-between pt-2 border-t border-gray-100">
                                <div className="flex items-center gap-1.5">
                                    <OutcomeIcon
                                        className={`w-4 h-4 ${iconColor}`}
                                    />
                                    <span className="text-sm font-medium text-gray-900">
                                        {trade.outcome}
                                    </span>
                                </div>
                                {trade.trade_type && (
                                    <span className="px-2 py-0.5 bg-gray-100 rounded text-xs text-gray-600">
                                        {trade.trade_type}
                                    </span>
                                )}
                            </div>
                        </div>
                    );
                })}
            </div>

            {/* Desktop Table View */}
            <div className="hidden lg:block overflow-x-auto">
                <table className="w-full">
                    <thead className="bg-gray-50">
                        <tr>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Time
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Ticket
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Type
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Volume
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Entry/Exit
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                P/L
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Outcome
                            </th>
                            <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                                Strategy
                            </th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-200">
                        {trades.map((trade) => {
                            const profitColor =
                                (trade.profit_usd || 0) >= 0
                                    ? "text-green-600"
                                    : "text-red-600";
                            const OutcomeIcon =
                                trade.outcome === "WIN"
                                    ? CheckCircle
                                    : trade.outcome === "LOSS"
                                      ? XCircle
                                      : MinusCircle;
                            const iconColor =
                                trade.outcome === "WIN"
                                    ? "text-green-500"
                                    : trade.outcome === "LOSS"
                                      ? "text-red-500"
                                      : "text-gray-500";

                            return (
                                <tr key={trade.id} className="hover:bg-gray-50">
                                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                                        {trade.close_time
                                            ? formatDistanceToNow(
                                                  new Date(trade.close_time),
                                                  { addSuffix: true },
                                              )
                                            : "N/A"}
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                                        {trade.ticket}
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap">
                                        <span
                                            className={`px-2 py-1 text-xs font-semibold rounded-full ${
                                                trade.type === "BUY"
                                                    ? "bg-blue-100 text-blue-800"
                                                    : "bg-orange-100 text-orange-800"
                                            }`}
                                        >
                                            {trade.type}
                                        </span>
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">
                                        {trade.volume}
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-900">
                                        {trade.entry_price?.toFixed(2)} →{" "}
                                        {trade.exit_price?.toFixed(2)}
                                    </td>
                                    <td
                                        className={`px-6 py-4 whitespace-nowrap text-sm font-semibold ${profitColor}`}
                                    >
                                        ${trade.profit_usd?.toFixed(2)} (
                                        {trade.profit_pips?.toFixed(1)}p)
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap">
                                        <div className="flex items-center gap-1">
                                            <OutcomeIcon
                                                className={`w-4 h-4 ${iconColor}`}
                                            />
                                            <span className="text-sm text-gray-900">
                                                {trade.outcome}
                                            </span>
                                        </div>
                                    </td>
                                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                                        <span className="px-2 py-1 bg-gray-100 rounded text-xs">
                                            {trade.trade_type}
                                        </span>
                                    </td>
                                </tr>
                            );
                        })}
                    </tbody>
                </table>
            </div>
        </div>
    );
}
