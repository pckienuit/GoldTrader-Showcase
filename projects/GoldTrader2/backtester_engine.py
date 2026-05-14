"""
Adaptive M1 Gold Grid Bot - Backtester Engine
High-precision backtester using same strategy logic as live execution
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import config
import utils
from data_provider import DataProvider
from risk_manager import RiskManager
from ml_regime import MLRegimePredictor
from strategy_logic import GridStrategy
from news_filter import NewsFilter

logger = utils.setup_logging()

class Backtester:
    """
    High-Precision Backtester
    
    Features:
    1. Imports and uses same strategy_logic and risk_manager as live
    2. Tick-by-tick simulation using M1 OHLC data
    3. Realistic spread, slippage, and commission modeling
    4. Complete trade logging
    5. Performance metrics calculation
    """
    
    def __init__(self, initial_balance=None):
        """
        Initialize Backtester
        initial_balance: starting capital (default from config)
        """
        self.initial_balance = initial_balance or config.INITIAL_BALANCE
        self.logger = logger
        
        # Initialize components (same as live!)
        self.risk_manager = RiskManager(self.initial_balance)
        self.ml_predictor = MLRegimePredictor()
        self.strategy = GridStrategy(self.risk_manager, self.ml_predictor)
        self.news_filter = NewsFilter()
        
        # Backtest state
        self.balance = self.initial_balance
        self.equity = self.initial_balance
        self.peak_balance = self.initial_balance
        
        # Trade history
        self.trades = []
        self.equity_curve = []
        
        # Market data
        self.data = None
        
        self.logger.info(f"Backtester initialized with ${self.initial_balance:,.2f}")
    
    # ========================================
    # DATA LOADING
    # ========================================
    
    def load_historical_data(self, csv_path=None):
        """
        Load historical M1 data from CSV
        
        csv_path: path to CSV file (default from config)
        Returns: True if successful
        """
        dp = DataProvider(mode=config.MODE_BACKTEST)
        
        self.logger.info("Loading historical data...")
        self.data = dp.load_csv_data(csv_path)
        
        if self.data.empty:
            self.logger.error("Failed to load historical data")
            return False
        
        # Calculate indicators and features
        self.logger.info("Calculating indicators...")
        self.data = dp.calculate_all_indicators(self.data)
        self.data = dp.create_ml_features(self.data)
        
        # Drop NaN rows
        self.data = self.data.dropna().reset_index(drop=True)
        
        self.logger.info(f"Loaded {len(self.data)} M1 candles")
        return True
    
    # ========================================
    # BACKTEST EXECUTION
    # ========================================
    
    def run_backtest(self, start_date=None, end_date=None):
        """
        Run backtest simulation
        
        start_date: start date string (default: auto-detect from data)
        end_date: end date string (default: auto-detect from data)
        Returns: backtest results dict
        """
        if self.data is None or self.data.empty:
            self.logger.error("No data loaded")
            return {}
        
        # Auto-detect date range from data if not provided
        if start_date is None:
            start_date = self.data['timestamp'].min()
            self.logger.info(f"Auto-detected start date: {start_date}")
        else:
            start_date = pd.to_datetime(start_date)
            
        if end_date is None:
            end_date = self.data['timestamp'].max()
            self.logger.info(f"Auto-detected end date: {end_date}")
        else:
            end_date = pd.to_datetime(end_date)
        
        start_dt = pd.to_datetime(start_date)
        end_dt = pd.to_datetime(end_date)
        
        # Filter data by date range
        mask = (self.data['timestamp'] >= start_dt) & (self.data['timestamp'] <= end_dt)
        backtest_data = self.data[mask].copy().reset_index(drop=True)
        
        if len(backtest_data) == 0:
            self.logger.error(f"No data in date range {start_date} to {end_date}")
            return {}
        
        self.logger.info(
            f"Running backtest: {start_dt.strftime('%Y-%m-%d')} to {end_dt.strftime('%Y-%m-%d')} "
            f"({len(backtest_data)} candles)"
        )
        
        # Train ML model on first portion of data
        train_size = min(20000, int(len(backtest_data) * 0.3))
        if train_size >= config.MIN_TRAINING_SAMPLES:
            self.logger.info(f"Training ML model on {train_size} samples...")
            train_data = backtest_data.head(train_size)
            try:
                self.ml_predictor.train_model(train_data)
            except Exception as e:
                self.logger.warning(f"ML training failed: {e}")
        
        # Simulate tick-by-tick
        for idx in range(len(backtest_data)):
            candle = backtest_data.iloc[idx]
            
            # Get market data up to current point
            current_data = backtest_data.iloc[:idx+1]
            
            # Simulate this candle
            self.simulate_tick(candle, current_data, idx)
            
            # Log progress
            if idx % 1000 == 0:
                progress = (idx / len(backtest_data)) * 100
                self.logger.info(
                    f"Progress: {progress:.1f}% - "
                    f"Balance: ${self.balance:,.2f}, "
                    f"Trades: {len(self.trades)}"
                )
        
        # Calculate metrics
        metrics = self.calculate_metrics()
        
        self.logger.info("Backtest complete!")
        self.logger.info(f"Final Balance: ${self.balance:,.2f}")
        self.logger.info(f"Total Trades: {len(self.trades)}")
        
        return metrics
    
    def simulate_tick(self, candle, historical_data, idx):
        """
        Simulate a single M1 candle
        
        Process:
        1. Check news filter
        2. Update ML parameters
        3. Check pending order triggers
        4. Check SL/TP hits
        5. Update breakeven and trailing stops
        6. Generate new entry signals
        7. Update equity curve
        
        candle: current M1 candle
        historical_data: all data up to current point
        idx: candle index
        """
        timestamp = candle['timestamp']
        open_price = candle['open']
        high_price = candle['high']
        low_price = candle['low']
        close_price = candle['close']
        
        # 1. Check news filter
        if self.news_filter.should_pause_grid(timestamp):
            self.logger.debug(f"{timestamp}: Trading paused due to news")
            return
        
        # 2. Update ML parameters every 60 candles (1 hour)
        ml_params = None
        if idx % 60 == 0 and idx > 0:
            try:
                ml_params = self.strategy.update_grid_params_from_ml(historical_data.tail(500))
            except:
                ml_params = None
        
        # Store ml_params for use in signal generation
        self._current_ml_params = ml_params if ml_params else getattr(self, '_current_ml_params', None)
        
        # 3. Process pending orders (check if triggered during this candle)
        self.process_pending_orders(high_price, low_price, close_price, timestamp)
        
        # 4. Check SL/TP hits on open positions
        self.check_sl_tp_hits(high_price, low_price, timestamp)
        
        # 5. Update breakeven and trailing stops
        positions_to_modify = self.strategy.check_breakeven(
            self.strategy.open_positions, close_price
        )
        positions_to_modify += self.strategy.apply_trailing_stop(
            self.strategy.open_positions, close_price, historical_data
        )
        
        # 6. Update trailing pending orders
        self.strategy.update_pending_orders(close_price)
        
        # 7. Generate new entry signals every 20 minutes (1200 candles)
        # More responsive for M1 timeframe (reduced from 240)
        if idx % 20 == 0:
            # Clear old pending orders before recalculating grid
            self.strategy.clear_pending_orders()
            
            # Get recent market data for ATR-based SL calculation
            recent_data = historical_data.tail(200) if len(historical_data) >= 200 else historical_data
            
            # Get stored ml_params
            ml_params = getattr(self, '_current_ml_params', None)
            
            # Recalculate grid levels WITH market_data for ATR-based SL
            self.strategy.calculate_grid_levels(
                close_price, 
                ml_params=ml_params,
                num_levels=3, 
                market_data=recent_data
            )
            
            # Generate signals WITH market_data and ml_params for proper filtering
            signals = self.strategy.get_entry_signals(
                close_price, 
                self.balance,
                market_data=recent_data,
                ml_params=ml_params
            )
            
            # Place pending orders
            for signal in signals:
                self.place_backtest_order(signal, timestamp)
        
        # 8. Update equity curve
        unrealized_pl = self.calculate_unrealized_pl(close_price)
        self.equity = self.balance + unrealized_pl
        
        self.equity_curve.append({
            'timestamp': timestamp,
            'balance': self.balance,
            'equity': self.equity,
            'positions': len(self.strategy.open_positions)
        })
        
        # Update peak balance
        if self.balance > self.peak_balance:
            self.peak_balance = self.balance
        
        # Update risk manager balance
        self.risk_manager.update_balance(self.balance)
    
    def process_pending_orders(self, high, low, close, timestamp):
        """
        Check if pending orders are triggered (REALISTIC execution)
        
        Improvements:
        1. Fill rejection (2% rate)
        2. Dynamic spread during high-vol
        3. Entry spread cost
        4. Realistic slippage modeling
        
        high: candle high
        low: candle low
        close: candle close
        timestamp: current time
        """
        for order in self.strategy.pending_orders[:]:  # Iterate over copy
            order_type = order['type']
            order_price = order['price']
            
            triggered = False
            fill_price = order_price
            
            # Determine current spread and slippage (dynamic based on vol session)
            if utils.is_high_volatility_session(timestamp):
                current_spread = config.BACKTEST_SPREAD_HIGH_VOL_PIPS
                current_slippage = config.BACKTEST_SLIPPAGE_HIGH_VOL_PIPS
            else:
                current_spread = config.BACKTEST_SPREAD_PIPS
                current_slippage = config.BACKTEST_SLIPPAGE_PIPS
            
            if order_type == 'BUY_LIMIT':
                # BUY_LIMIT triggers when price drops to order price
                if low <= order_price:
                    triggered = True
                    # Realistic fill: order price + slippage + half spread
                    fill_price = order_price + utils.pips_to_price(current_slippage)
                    fill_price += utils.pips_to_price(current_spread / 2)  # Entry cost
            
            elif order_type == 'SELL_LIMIT':
                # SELL_LIMIT triggers when price rises to order price
                if high >= order_price:
                    triggered = True
                    # Realistic fill: order price - slippage - half spread
                    fill_price = order_price - utils.pips_to_price(current_slippage)
                    fill_price -= utils.pips_to_price(current_spread / 2)  # Entry cost
            
            if triggered:
                # REALISTIC: Random fill rejection (2% rate)
                if np.random.random() < config.BACKTEST_FILL_REJECTION_RATE:
                    self.logger.debug(
                        f"{timestamp}: Order REJECTED: {order_type} @ {order_price:.2f}"
                    )
                    continue  # Skip this fill
                
                # Open position
                pos_type = 'BUY' if 'BUY' in order_type else 'SELL'
                position = {
                    'ticket': len(self.trades) + 1000,  # Fake ticket
                    'type': pos_type,
                    'type_name': pos_type,  # For strategy_logic compatibility
                    'price': fill_price,
                    'price_open': fill_price,  # MT5 format compatibility
                    'volume': order['volume'],
                    'sl': order['sl'],
                    'tp': order['tp'],
                    'open_time': timestamp,
                    'comment': order.get('comment', ''),
                    'breakeven_set': False
                }
                
                self.strategy.add_position(position)
                self.strategy.pending_orders.remove(order)
                
                self.logger.debug(
                    f"{timestamp}: Pending filled: {position['type']} @ {fill_price:.2f} "
                    f"(spread={current_spread:.1f}p, slip={current_slippage:.1f}p)"
                )
    
    def check_sl_tp_hits(self, high, low, timestamp):
        """
        Check if any positions hit SL or TP
        
        high: candle high
        low: candle low
        timestamp: current time
        """
        for position in self.strategy.open_positions[:]:  # Iterate overopy
            pos_type = position['type']
            entry_price = position['price']
            sl = position['sl']
            tp = position['tp']
            volume = position['volume']
            
            hit_sl = False
            hit_tp = False
            exit_price = None
            exit_reason = ""
            
            if pos_type == 'BUY':
                # Check SL (below entry)
                if low <= sl:
                    hit_sl = True
                    exit_price = sl - utils.pips_to_price(config.BACKTEST_SLIPPAGE_PIPS)
                    exit_reason = "SL"
                # Check TP (above entry)
                elif high >= tp:
                    hit_tp = True
                    # BUY close = sell at bid. TP is set at target price.
                    # No extra spread needed - TP already accounts for realistic target
                    exit_price = tp
                    exit_reason = "TP"
            
            elif pos_type == 'SELL':
                # Check SL (above entry)
                if high >= sl:
                    hit_sl = True
                    exit_price = sl + utils.pips_to_price(config.BACKTEST_SLIPPAGE_PIPS)
                    exit_reason = "SL"
                # Check TP (below entry)
                elif low <= tp:
                    hit_tp = True
                    # SELL close = buy at ask. TP is set at target price.
                    # No extra spread needed - TP already accounts for realistic target
                    exit_price = tp
                    exit_reason = "TP"
            
            if hit_sl or hit_tp:
                # Close position
                profit_usd = utils.calculate_profit_usd(
                    entry_price, exit_price, volume, pos_type
                )
                profit_pips = utils.calculate_profit_pips(
                    entry_price, exit_price, pos_type
                )
                
                # Apply commission
                commission = config.BACKTEST_COMMISSION_PER_LOT * volume
                profit_usd -= commission
                
                # Update balance
                self.balance += profit_usd
                
                # Record trade
                trade = {
                    'ticket': position['ticket'],
                    'type': pos_type,
                    'volume': volume,
                    'entry_price': entry_price,
                    'exit_price': exit_price,
                    'entry_time': position['open_time'],
                    'exit_time': timestamp,
                    'profit_usd': profit_usd,
                    'profit_pips': profit_pips,
                    'exit_reason': exit_reason,
                    'comment': position.get('comment', ''),
                    'hold_time_minutes': (timestamp - position['open_time']).total_seconds() / 60,
                    'outcome': 'WIN' if profit_pips > 0 else 'LOSS',
                    'regime': self.strategy.current_regime,
                    'grid_step_used': self.strategy.current_grid_step,
                    'tp_used': self.strategy.current_tp
                }
                self.trades.append(trade)
                
                # Remove from open positions
                self.strategy.remove_position(position['ticket'])
                
                self.logger.debug(
                    f"{timestamp}: Closed {pos_type} @ {exit_price:.2f}, "
                    f"P/L: ${profit_usd:.2f} ({profit_pips:.1f} pips), Reason: {exit_reason}"
                )
    
    def calculate_unrealized_pl(self, current_price):
        """
        Calculate unrealized P/L for open positions
        
        current_price: current market price
        Returns: total unrealized P/L in USD
        """
        total_pl = 0.0
        
        for position in self.strategy.open_positions:
            profit = utils.calculate_profit_usd(
                position['price'],
                current_price,
                position['volume'],
                position['type']
            )
            total_pl += profit
        
        return total_pl
    
    def place_backtest_order(self, signal, timestamp):
        """
        Place order in backtest (add to pending orders)
        
        signal: entry signal dict
        timestamp: current time
        """
        order = self.strategy.create_pending_order(
            order_type=signal['action'],
            price=signal['price'],
            volume=signal['volume'],
            sl=signal['sl'],
            tp=signal['tp'],
            comment=signal.get('comment', '')
        )
        order['timestamp'] = timestamp
    
    # ========================================
    # PERFORMANCE METRICS
    # ========================================
    
    def calculate_metrics(self):
        """
        Calculate comprehensive performance metrics
        
        Returns: dict with performance metrics
        """
        if len(self.trades) == 0:
            return {'error': 'No trades executed'}
        
        trades_df = pd.DataFrame(self.trades)
        
        # Basic metrics
        total_trades = len(trades_df)
        winning_trades = len(trades_df[trades_df['profit_usd'] > 0])
        losing_trades = len(trades_df[trades_df['profit_usd'] < 0])
        
        win_rate = winning_trades / total_trades if total_trades > 0 else 0
        
        total_profit = trades_df['profit_usd'].sum()
        total_pips = trades_df['profit_pips'].sum()
        
        avg_win = trades_df[trades_df['profit_usd'] > 0]['profit_usd'].mean() if winning_trades > 0 else 0
        avg_loss = trades_df[trades_df['profit_usd'] < 0]['profit_usd'].mean() if losing_trades > 0 else 0
        
        # Risk metrics
        final_balance = self.balance
        total_return = (final_balance - self.initial_balance) / self.initial_balance * 100
        
        # Drawdown
        equity_df = pd.DataFrame(self.equity_curve)
        equity_df['peak'] = equity_df['balance'].cummax()
        equity_df['drawdown'] = (equity_df['peak'] - equity_df['balance']) / equity_df['peak'] * 100
        max_drawdown = equity_df['drawdown'].max()
        
        # Sharpe Ratio (simplified, assuming daily returns)
        if len(equity_df) > 1:
            equity_df['returns'] = equity_df['balance'].pct_change()
            sharpe_ratio = (equity_df['returns'].mean() / equity_df['returns'].std()) * np.sqrt(252) if equity_df['returns'].std() > 0 else 0
        else:
            sharpe_ratio = 0
        
        # Profit Factor
        gross_profit = trades_df[trades_df['profit_usd'] > 0]['profit_usd'].sum()
        gross_loss = abs(trades_df[trades_df['profit_usd'] < 0]['profit_usd'].sum())
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0
        
        metrics = {
            'initial_balance': self.initial_balance,
            'final_balance': final_balance,
            'total_return_pct': total_return,
            'total_profit_usd': total_profit,
            'total_profit_pips': total_pips,
            'total_trades': total_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': win_rate,
            'avg_win': avg_win,
            'avg_loss': avg_loss,
            'profit_factor': profit_factor,
            'max_drawdown_pct': max_drawdown,
            'sharpe_ratio': sharpe_ratio,
            'peak_balance': self.peak_balance
        }
        
        return metrics
    
    def generate_report(self):
        """
        Generate comprehensive backtest report
        
        Returns: formatted report string
        """
        metrics = self.calculate_metrics()
        
        if 'error' in metrics:
            return f"Backtest Report: {metrics['error']}"
        
        report = "\n" + "="*60 + "\n"
        report += "BACKTEST REPORT - Adaptive M1 Gold Grid Bot\n"
        report += "="*60 + "\n\n"
        
        report += "CAPITAL:\n"
        report += f"  Initial Balance:    ${metrics['initial_balance']:,.2f}\n"
        report += f"  Final Balance:      ${metrics['final_balance']:,.2f}\n"
        report += f"  Peak Balance:       ${metrics['peak_balance']:,.2f}\n"
        report += f"  Total Return:       {metrics['total_return_pct']:.2f}%\n"
        report += f"  Total Profit (USD): ${metrics['total_profit_usd']:,.2f}\n"
        report += f"  Total Profit (Pips): {metrics['total_profit_pips']:.1f}\n\n"
        
        report += "TRADES:\n"
        report += f"  Total Trades:       {metrics['total_trades']}\n"
        report += f"  Winning Trades:     {metrics['winning_trades']}\n"
        report += f"  Losing Trades:      {metrics['losing_trades']}\n"
        
        # Show winrate only if sufficient trades
        if metrics['total_trades'] >= 10:
            report += f"  Win Rate:           {metrics['win_rate']*100:.1f}%\n"
        else:
            report += f"  Win Rate:           Insufficient data (<10 trades)\n"
        
        report += f"  Average Win:        ${metrics['avg_win']:.2f}\n"
        report += f"  Average Loss:       ${metrics['avg_loss']:.2f}\n"
        report += f"  Profit Factor:      {metrics['profit_factor']:.2f}\n\n"
        
        report += "RISK METRICS:\n"
        report += f"  Max Drawdown:       {metrics['max_drawdown_pct']:.2f}%\n"
        report += f"  Sharpe Ratio:       {metrics['sharpe_ratio']:.2f}\n\n"
        
        report += "="*60 + "\n"
        
        return report


# ========================================
# MAIN - Test backtester
# ========================================
if __name__ == "__main__":
    print("Testing Backtester...")
    print("Note: This requires historical CSV data\n")
    
    # Initialize backtester
    bt = Backtester(initial_balance=10000)
    
    # Check if demo data exists, otherwise create it
    import os
    if not os.path.exists(config.HISTORICAL_DATA_PATH):
        print("Creating demo historical data...")
        utils.ensure_directory_exists(config.HISTORICAL_DATA_PATH)
        
        # Create sample data
        dates = pd.date_range(start='2024-01-01', periods=10000, freq='1min')
        np.random.seed(42)
        
        trend = np.linspace(2000, 2050, 10000)
        noise = np.random.randn(10000).cumsum() * 2
        
        demo_data = pd.DataFrame({
            'timestamp': dates,
            'open': trend + noise,
            'high': trend + noise + abs(np.random.randn(10000) * 3),
            'low': trend + noise - abs(np.random.randn(10000) * 3),
            'close': trend + noise + np.random.randn(10000) * 1,
            'volume': np.random.randint(100, 1000, 10000)
        })
        
        demo_data.to_csv(config.HISTORICAL_DATA_PATH, index=False)
        print(f"Created demo data: {config.HISTORICAL_DATA_PATH}\n")
    
    # Load data
    if bt.load_historical_data():
        # Run backtest
        print("Running backtest...")
        metrics = bt.run_backtest()
        
        # Generate report
        report = bt.generate_report()
        print(report)
        
        print("\n✓ Backtester tested successfully")
    else:
        print("Failed to load data")
