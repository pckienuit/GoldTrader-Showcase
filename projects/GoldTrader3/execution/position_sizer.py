import MetaTrader5 as mt5
from loguru import logger
from core.config_manager import config


class PositionSizer:
    def __init__(self):
        self.max_risk_pct = config.risk.max_risk_per_trade_pct
        self.max_daily_dd = config.risk.max_daily_drawdown_pct
        self.max_total_dd = config.risk.max_total_drawdown_pct
        # Fallback to config value; will be overwritten by update_initial_balance()
        # after MT5 connects so we use the REAL account balance, not a hardcoded number.
        self.initial_balance = config.risk.initial_balance
        self.symbol = config.mt5.symbol

    def update_initial_balance(self) -> bool:
        """
        Fetch the REAL account balance from MT5 and use it as the drawdown baseline.
        Must be called AFTER mt5.initialize() succeeds.
        Returns True on success.
        """
        info = mt5.account_info()
        if info is None:
            logger.error("update_initial_balance: mt5.account_info() returned None.")
            return False
        self.initial_balance = info.balance
        logger.info(f"Drawdown baseline set from MT5: initial_balance = {self.initial_balance:.2f} USD")
        return True

    def check_drawdown_limits(self, account_info) -> bool:
        """
        Check if we reached the maximum allowed drawdown (20% total or 5% daily).
        Returns True if trading is allowed, False if stopped.
        """
        if account_info is None:
            return False
            
        equity = account_info.equity
        balance = account_info.balance
        
        # Calculate total drawdown from initial balance
        if equity < self.initial_balance:
            total_dd_pct = ((self.initial_balance - equity) / self.initial_balance) * 100
            if total_dd_pct >= self.max_total_dd:
                logger.critical(f"HARD STOP: Total Drawdown {total_dd_pct:.2f}% reached limit {self.max_total_dd}%!")
                return False
                
        # Calculate daily drawdown (approximate by using balance vs equity)
        # In a real system you'd track start-of-day balance in DB, 
        # but comparing equity to current balance gives open DD.
        if equity < balance:
            open_dd_pct = ((balance - equity) / balance) * 100
            if open_dd_pct >= self.max_daily_dd:
                logger.warning(f"DAILY STOP: Open Drawdown {open_dd_pct:.2f}% reached limit {self.max_daily_dd}%!")
                return False
                
        return True

    def calculate_lot_size(self, sl_points: float, strategy_name: str = "default") -> float:
        """
        Calculate lot size based on account equity, risk %, and SL distance.
        Formula: risk_amount = equity * (risk_pct / 100)
                 lot_size = risk_amount / (sl_points * tick_value_per_lot)
        """
        account_info = mt5.account_info()
        if not self.check_drawdown_limits(account_info):
            return 0.0

        equity = account_info.equity
        
        # Risk amount in deposit currency (USD/Cent)
        # Modify risk if it's grid trading based on config, but standard uses max_risk
        risk_pct = self.max_risk_pct
        if strategy_name == "Grid Trading":
            risk_pct = config.strategies.grid_trading.lot_per_level_pct
            
        risk_amount = equity * (risk_pct / 100.0)
        
        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            logger.error(f"Cannot find symbol info for {self.symbol}")
            return 0.0
            
        tick_value = symbol_info.trade_tick_value
        tick_size = symbol_info.trade_tick_size
        
        # Number of ticks in SL
        sl_ticks = sl_points / tick_size
        if sl_ticks <= 0:
            return symbol_info.volume_min
            
        # Value of 1 lot moving sl_ticks
        sl_value_1_lot = sl_ticks * tick_value
        
        if sl_value_1_lot == 0:
            return symbol_info.volume_min
            
        calculated_lot = risk_amount / sl_value_1_lot
        
        # Clip to min/max allowed by broker
        lot_size = max(symbol_info.volume_min, min(calculated_lot, symbol_info.volume_max))
        
        # Round to step
        step = symbol_info.volume_step
        lot_size = round(lot_size / step) * step
        
        # Ensure we don't go below min again after rounding
        lot_size = max(symbol_info.volume_min, lot_size)
        
        logger.debug(f"{strategy_name} Sizer: Equity {equity:.2f}, Risk {risk_amount:.2f}, SL Points {sl_points:.2f} -> Lot: {lot_size}")
        return float(lot_size)
