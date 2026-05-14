import time
import schedule
from loguru import logger
import MetaTrader5 as mt5

from core.logger import get_logger
from core.config_manager import config
from core.mt5_connector import MT5Connector

from analysis.indicators import prepare_indicators
from analysis.market_classifier import MarketClassifier

from strategies.dual_momentum import DualMomentum
from strategies.hf_scalping import HFScalping
from strategies.range_fade import RangeFade
from strategies.grid_trading import GridTrading

from execution.order_executor import OrderExecutor
from execution.sl_tp_manager import SlTpManager

from learning.performance_tracker import PerformanceTracker
from learning.fuzzy_learner import FuzzyLearner

class GoldTraderBot:
    def __init__(self):
        self.connector = MT5Connector()
        self.tracker = PerformanceTracker()
        self.learner = FuzzyLearner(self.tracker)
        # Pass learner so MarketClassifier can scale fuzzy confidence by learned weights
        self.classifier = MarketClassifier(learner=self.learner)
        self.executor = OrderExecutor(self.connector)
        self.sl_tp = SlTpManager(self.connector, self.executor)
        
        # Initialize enabled strategies
        self.strategies = []
        if config.strategies.dual_momentum.enabled:
            self.strategies.append(DualMomentum())
        if config.strategies.hf_scalping.enabled:
            self.strategies.append(HFScalping())
        if config.strategies.range_fade.enabled:
            self.strategies.append(RangeFade())
        if config.strategies.grid_trading.enabled:
            self.strategies.append(GridTrading())
            
        logger.info(f"Initialized {len(self.strategies)} active strategies.")
        self.trade_count = 0
        self._sync_tick = 0  # throttle: sync DB every 60 seconds

    def start(self):
        """Start the bot execution loop."""
        logger.info("Starting GoldTrader3 Bot...")
        if not self.connector.connect():
            logger.error("Failed to connect to MT5. Exiting.")
            return

        # Fetch REAL account balance as drawdown baseline.
        # Must happen AFTER connect so mt5.account_info() is available.
        self.executor.sizer.update_initial_balance()

        # Main loop (1 tick per second check)
        logger.info("Entering main execution loop (24/5 watchdog active).")
        try:
            while True:
                self.run_cycle()
                time.sleep(1) # 1 second cycle
        except KeyboardInterrupt:
            logger.info("Bot stopped by user.")
        except Exception as e:
            logger.exception(f"Fatal error in main loop: {e}")
        finally:
            self.connector.disconnect()

    def run_cycle(self):
        """Executed every second."""
        if not self.connector.ensure_connection():
            return
            
        tick = self.connector.get_tick()
        if not tick:
            return

        # 1. Fetch M1 data and update indicators once a minute or on new bar
        # For simplicity in this structure, we run it frequently, but ideally 
        # you'd implement a "is_new_bar" check to save CPU.
        # Let's assume we fetch 100 bars for calculation
        df_m1 = self.connector.get_market_data("M1", num_bars=100)
        df_m5 = self.connector.get_market_data("M5", num_bars=100)
        
        if df_m1 is None or df_m5 is None or len(df_m1) < 50:
            return

        # Calculate indicators
        # Dual momentum uses M5, others might use M1 or M5
        df_m1_ind = prepare_indicators(df_m1)
        df_m5_ind = prepare_indicators(df_m5)
        
        current_atr = df_m1_ind['atr_14'].iloc[-1]

        # 2. Update SL/TP continuously on every tick
        self.sl_tp.update_sl_tp(current_atr, tick)

        # 3. Market Classification
        market_class = self.classifier.classify(df_m1_ind)

        # 4. Strategy Execution
        for strategy in self.strategies:
            if not strategy.should_activate(market_class):
                continue
                
            # Route to correct timeframe data
            data = df_m5_ind if strategy.config.get('timeframe') == 'M5' else df_m1_ind
            
            signal = strategy.analyze(data, market_class)
            
            if signal:
                logger.debug(f"Executing: {signal}")
                success = self.executor.execute_signal(signal)
                
        # 5. Sync closed trades to DB and trigger learning
        self._sync_tick += 1
        if self._sync_tick >= 60:  # every ~60 seconds
            self._sync_tick = 0
            new_trades = self.tracker.sync_closed_trades(
                connector=self.connector,
                magic=config.mt5.magic_number,
                market_state=market_class.get("market_state", "unknown"),
            )
            if new_trades:
                self.trade_count += new_trades
                logger.info(f"Trade count updated: {self.trade_count} total closed trades.")
                self.learner.evaluate_and_update(self.trade_count)

if __name__ == "__main__":
    bot = GoldTraderBot()
    bot.start()
