import { Activity } from "lucide-react";
import { useBotStatus } from "./hooks/useBotStatus";
import { usePositions } from "./hooks/usePositions";
import { useTrades } from "./hooks/useTrades";
import { StatusCard } from "./components/StatusCard";
import { PositionsTable } from "./components/PositionsTable";
import { TradeHistory } from "./components/TradeHistory";
import { DecisionMetrics } from "./components/DecisionMetrics";

function App() {
    const { status, loading: statusLoading } = useBotStatus();
    const { positions, loading: positionsLoading } = usePositions();
    const { trades, loading: tradesLoading } = useTrades();

    return (
        <div className="min-h-screen bg-gray-50">
            {/* Header */}
            <header className="bg-white shadow-sm border-b border-gray-200 sticky top-0 z-50">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3 sm:py-4">
                    <div className="flex items-center justify-between flex-wrap gap-2">
                        <div className="flex items-center gap-2 sm:gap-3">
                            <div className="p-1.5 sm:p-2 bg-primary-500 rounded-lg">
                                <Activity className="w-5 h-5 sm:w-6 sm:h-6 text-white" />
                            </div>
                            <div>
                                <h1 className="text-lg sm:text-2xl font-bold text-gray-900">
                                    GoldTrader2
                                </h1>
                                <p className="text-xs sm:text-sm text-gray-500 hidden sm:block">
                                    Real-time monitoring & analytics
                                </p>
                            </div>
                        </div>
                        <div className="flex items-center gap-2 min-h-[44px]">
                            <div className="w-2 h-2 rounded-full bg-green-500 animate-pulse"></div>
                            <span className="text-sm text-gray-600">Live</span>
                        </div>
                    </div>
                </div>
            </header>

            {/* Main Content */}
            <main className="max-w-7xl mx-auto px-3 sm:px-4 lg:px-8 py-4 sm:py-6 lg:py-8">
                <div className="space-y-4 sm:space-y-6">
                    {/* Bot Status Card */}
                    <StatusCard status={status} loading={statusLoading} />

                    {/* Decision Metrics - ML Parameters, Adaptive Settings, Market Filters */}
                    <DecisionMetrics status={status} />

                    {/* Open Positions */}
                    <PositionsTable
                        positions={positions}
                        loading={positionsLoading}
                    />

                    {/* Trade History */}
                    <TradeHistory trades={trades} loading={tradesLoading} />
                </div>
            </main>

            {/* Footer */}
            <footer className="bg-white border-t border-gray-200 mt-12">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-4">
                    <p className="text-center text-sm text-gray-500">
                        GoldTrader2 © 2026 | Powered by Supabase Realtime
                    </p>
                </div>
            </footer>
        </div>
    );
}

export default App;
