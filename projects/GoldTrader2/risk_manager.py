"""
Adaptive M1 Gold Grid Bot - Risk Manager Module
Handles position sizing, compounding, and de-leverage logic
"""

import numpy as np
import config
import utils

logger = utils.setup_logging()

class RiskManager:
    """
    Risk Manager for position sizing and capital protection
    
    Features:
    1. Compounding lot calculation based on current balance
    2. De-leverage when balance milestones reached
    3. Global equity stop loss
    4. Margin requirement validation
    """
    
    def __init__(self, initial_balance=None):
        """
        Initialize Risk Manager
        initial_balance: starting capital (default from config)
        """
        self.initial_balance = initial_balance or config.INITIAL_BALANCE
        self.current_balance = self.initial_balance
        self.peak_balance = self.initial_balance
        self.profit_locked = False
        self.logger = logger
        
        self.logger.info(f"Risk Manager initialized with ${self.initial_balance:,.2f}")
    
    # ========================================
    # LOT SIZE CALCULATION
    # ========================================
    
    def calculate_lot_size(self, balance, risk_pct, sl_pips):
        """
        Calculate lot size based on risk percentage and stop loss
        
        Formula:
        Risk_Amount = Balance × Risk%
        Pip_Value = Lot_Size × Contract_Size × Pip_Size
        Risk_Amount = Pip_Value × SL_Pips
        
        Solving for Lot_Size:
        Lot_Size = Risk_Amount / (SL_Pips × Contract_Size × Pip_Size)
        
        balance: current account balance
        risk_pct: risk percentage (e.g., 1.5 for 1.5%)
        sl_pips: stop loss in pips
        Returns: lot size (normalized to valid MT5 volume)
        """
        # Calculate risk amount in USD
        risk_amount = balance * (risk_pct / 100.0)
        
        # LOT SIZE SAFETY CAP: cap dollar risk to absolute maximum
        max_risk_usd = getattr(config, 'MAX_RISK_PER_TRADE_USD', 100.0)
        if risk_amount > max_risk_usd:
            self.logger.info(
                f"Risk capped: ${risk_amount:.2f} -> ${max_risk_usd:.2f} (MAX_RISK_PER_TRADE_USD)"
            )
            risk_amount = max_risk_usd
        
        # Calculate lot size
        # For XAUUSD: 1 pip = $0.01, Contract = 100 oz
        # Pip value per lot = Contract_Size × Pip_Size = 100 × 0.01 = 1.0
        pip_value_per_lot = config.XAUUSD_TRADE_CONTRACT_SIZE * config.XAUUSD_POINT
        
        lot_size = risk_amount / (sl_pips * pip_value_per_lot)
        
        # Normalize to valid MT5 volume
        lot_size = utils.normalize_lot_size(lot_size)
        
        # ENFORCE MAXIMUM LOT SIZE - Never trade above this regardless of calculation
        max_lot = getattr(config, 'MAX_LOT_SIZE', 0.50)
        if lot_size > max_lot:
            self.logger.warning(
                f"Lot size capped: {lot_size:.4f} -> {max_lot} (MAX_LOT_SIZE safety cap)"
            )
            lot_size = max_lot
        
        # ENFORCE MINIMUM LOT SIZE - Never trade below this
        if lot_size < config.MIN_LOT_SIZE:
            lot_size = config.MIN_LOT_SIZE
            self.logger.info(
                f"Lot size enforced to minimum: {config.MIN_LOT_SIZE} "
                f"(calculated: {risk_amount / (sl_pips * pip_value_per_lot):.4f})"
            )
        
        self.logger.debug(
            f"Lot Size Calc: Balance=${balance:,.2f}, Risk={risk_pct}%, "
            f"SL={sl_pips} pips -> Lot={lot_size}"
        )
        
        return lot_size
    
    # ========================================
    # DE-LEVERAGE LOGIC
    # ========================================
    
    def get_current_risk_percentage(self, balance=None):
        """
        Get current risk percentage with de-leverage, profit lock, and high-volatility logic
        
        Risk Priority (most conservative wins):
        1. Profit locked: 0.3%
        2. De-leveraged: 0.3% (reduced from 0.5%)
        3. High-volatility session: Base risk × 70%
        4. Normal: 0.5% (reduced from 1.0%)
        
        balance: current balance (uses self.current_balance if None)
        Returns: risk percentage to use
        """
        if balance is None:
            balance = self.current_balance
        
        # Check profit lock first (most conservative)
        profit_lock_threshold = self.initial_balance * config.PROFIT_LOCK_MULTIPLIER
        if balance >= profit_lock_threshold and not self.profit_locked:
            self.profit_locked = True
            self.peak_balance = balance
            self.logger.info(
                f"PROFIT LOCKED: Balance ${balance:,.2f} >= "
                f"${profit_lock_threshold:,.2f}, reducing risk to 0.3%"
            )
        
        if self.profit_locked:
            return 0.3  # Ultra-conservative when protecting profit
        
        # Normal de-leverage logic
        deleverage_threshold = self.initial_balance * config.DELEVERAGE_MULTIPLIER
        
        if balance >= deleverage_threshold:
            risk_pct = config.DELEVERAGE_RISK_PERCENT
            self.logger.debug(
                f"De-leverage: Balance ${balance:,.2f} >= "
                f"${deleverage_threshold:,.2f}, Risk={risk_pct}%"
            )
        else:
            risk_pct = config.BASE_RISK_PERCENT
        
        # Apply high-volatility reduction
        if utils.is_high_volatility_session():
            risk_pct = risk_pct * config.HIGH_VOL_RISK_MULTIPLIER
            self.logger.debug(
                f"High-volatility session: Risk reduced to {risk_pct:.2f}%"
            )
        
        return risk_pct
    
    def update_balance(self, new_balance):
        """
        Update current balance and track peak
        new_balance: updated balance value
        """
        old_balance = self.current_balance
        self.current_balance = new_balance
        
        # Update peak balance
        if new_balance > self.peak_balance:
            self.peak_balance = new_balance
        
        # Check for de-leverage threshold crossing
        old_risk = self.get_current_risk_percentage(old_balance)
        new_risk = self.get_current_risk_percentage(new_balance)
        
        if old_risk != new_risk:
            self.logger.info(
                f"Risk percentage changed: {old_risk}% -> {new_risk}% "
                f"(Balance: ${old_balance:,.2f} -> ${new_balance:,.2f})"
            )
    
    # ========================================
    # EQUITY PROTECTION
    # ========================================
    
    def check_equity_stop(self, equity, threshold_pct=None):
        """
        Check if equity stop loss is triggered
        
        Global Equity Stop: Stop trading if equity drops below threshold
        Profit Lock Stop: Stop if equity drops from peak after profit lock
        
        equity: current equity
        threshold_pct: equity stop percentage (default from config)
        Returns: True if stop is triggered
        """
        if threshold_pct is None:
            threshold_pct = config.EQUITY_STOP_LOSS_PERCENT
        
        # Check profit lock stop first (from peak)
        if self.profit_locked:
            profit_lock_stop = self.peak_balance * (1 - config.PROFIT_LOCK_STOP_PERCENT / 100.0)
            if equity < profit_lock_stop:
                self.logger.critical(
                    f"PROFIT LOCK STOP TRIGGERED: Equity ${equity:,.2f} < "
                    f"${profit_lock_stop:,.2f} ({config.PROFIT_LOCK_STOP_PERCENT}% from peak ${self.peak_balance:,.2f})"
                )
                return True
        
        # Check global equity stop (from initial)
        min_equity = self.initial_balance * (1 - threshold_pct / 100.0)
        
        if equity < min_equity:
            self.logger.critical(
                f"EQUITY STOP TRIGGERED: Equity ${equity:,.2f} < "
                f"${min_equity:,.2f} ({threshold_pct}% loss from initial)"
            )
            return True
        
        return False
    
    def should_pause_trading(self, equity=None, drawdown_pct=None):
        """
        Determine if trading should be paused
        
        Pause conditions:
        1. Equity stop triggered
        2. Excessive drawdown
        
        equity: current equity
        drawdown_pct: current drawdown percentage
        Returns: True if trading should pause
        """
        # Check equity stop
        if equity is not None and self.check_equity_stop(equity):
            return True
        
        # Check drawdown
        if drawdown_pct is not None and drawdown_pct > config.EQUITY_STOP_LOSS_PERCENT:
            self.logger.warning(
                f"Excessive drawdown: {drawdown_pct:.1f}%, pausing trading"
            )
            return True
        
        return False
    
    # ========================================
    # MARGIN MANAGEMENT
    # ========================================
    
    def calculate_margin_requirement(self, volume, price, leverage=100):
        """
        Calculate margin required for a position
        
        volume: lot size
        price: current XAUUSD price
        leverage: account leverage
        Returns: required margin in USD
        """
        return utils.calculate_required_margin(volume, price, leverage)
    
    def check_margin_availability(self, balance, used_margin, new_volume, price, leverage=100):
        """
        Check if there's enough free margin for a new position
        
        balance: account balance
        used_margin: currently used margin
        new_volume: lot size for new position
        price: current price
        leverage: account leverage
        Returns: True if sufficient margin available
        """
        required_margin = self.calculate_margin_requirement(new_volume, price, leverage)
        free_margin = balance - used_margin
        
        # Keep 20% buffer
        available_margin = free_margin * 0.8
        
        if required_margin > available_margin:
            self.logger.warning(
                f"Insufficient margin: Required ${required_margin:,.2f}, "
                f"Available ${available_margin:,.2f}"
            )
            return False
        
        return True
    
    # ========================================
    # POSITION LIMITS
    # ========================================
    
    def can_open_new_position(self, current_positions_count):
        """
        Check if new position can be opened based on position limits
        
        current_positions_count: number of currently open positions
        Returns: True if new position allowed
        """
        if current_positions_count >= config.MAX_CONCURRENT_POSITIONS:
            self.logger.warning(
                f"Max positions reached: {current_positions_count}/{config.MAX_CONCURRENT_POSITIONS}"
            )
            return False
        
        return True
    
    # ========================================
    # PERFORMANCE METRICS
    # ========================================
    
    def calculate_current_drawdown(self, balance, peak_balance=None):
        """
        Calculate current drawdown percentage
        
        Drawdown = (Peak_Balance - Current_Balance) / Peak_Balance × 100%
        
        balance: current balance
        peak_balance: peak balance (uses initial if None)
        Returns: drawdown percentage
        """
        if peak_balance is None:
            peak_balance = max(self.initial_balance, balance)
        
        if peak_balance == 0:
            return 0.0
        
        drawdown = (peak_balance - balance) / peak_balance * 100.0
        return max(0.0, drawdown)  # Drawdown can't be negative
    
    def calculate_return_percentage(self, balance):
        """
        Calculate return on initial capital
        
        Return% = (Current_Balance - Initial_Balance) / Initial_Balance × 100%
        
        balance: current balance
        Returns: return percentage
        """
        if self.initial_balance == 0:
            return 0.0
        
        return (balance - self.initial_balance) / self.initial_balance * 100.0
    
    # ========================================
    # SUMMARY
    # ========================================
    
    def get_risk_summary(self, balance=None, equity=None):
        """
        Get comprehensive risk summary
        
        balance: current balance
        equity: current equity
        Returns: dict with risk metrics
        """
        if balance is None:
            balance = self.current_balance
        
        if equity is None:
            equity = balance
        
        return {
            'initial_balance': self.initial_balance,
            'current_balance': balance,
            'current_equity': equity,
            'return_pct': self.calculate_return_percentage(balance),
            'drawdown_pct': self.calculate_current_drawdown(balance),
            'current_risk_pct': self.get_current_risk_percentage(balance),
            'equity_stop_triggered': self.check_equity_stop(equity),
            'deleverage_active': balance >= (self.initial_balance * config.DELEVERAGE_MULTIPLIER)
        }


# ========================================
# MAIN - Test risk manager
# ========================================
if __name__ == "__main__":
    print("Testing Risk Manager...")
    
    # Initialize
    rm = RiskManager(initial_balance=10000)
    
    # Test 1: Lot size calculation
    print("\n1. Testing lot size calculation:")
    lot = rm.calculate_lot_size(balance=10000, risk_pct=1.5, sl_pips=50)
    print(f"   Balance: $10,000, Risk: 1.5%, SL: 50 pips -> Lot: {lot}")
    
    # Test 2: De-leverage logic
    print("\n2. Testing de-leverage logic:")
    print(f"   Balance $10,000 -> Risk: {rm.get_current_risk_percentage(10000)}%")
    print(f"   Balance $20,000 -> Risk: {rm.get_current_risk_percentage(20000)}%")
    print(f"   Balance $25,000 -> Risk: {rm.get_current_risk_percentage(25000)}%")
    
    # Test 3: Update balance and trigger de-leverage
    print("\n3. Testing balance update with de-leverage:")
    rm.update_balance(15000)
    print(f"   Updated to $15,000")
    rm.update_balance(20000)
    print(f"   Updated to $20,000 (de-leverage should trigger)")
    
    # Test 4: Equity stop
    print("\n4. Testing equity stop:")
    print(f"   Equity $9,000: Stop = {rm.check_equity_stop(9000)}")
    print(f"   Equity $7,000: Stop = {rm.check_equity_stop(7000)}")
    print(f"   Equity $5,000: Stop = {rm.check_equity_stop(5000)}")
    
    # Test 5: Margin calculation
    print("\n5. Testing margin calculation:")
    margin = rm.calculate_margin_requirement(volume=0.1, price=2000, leverage=100)
    print(f"   Volume: 0.1, Price: 2000, Leverage: 100 -> Margin: ${margin:,.2f}")
    
    # Test 6: Position limits
    print("\n6. Testing position limits:")
    print(f"   2 positions: Can open = {rm.can_open_new_position(2)}")
    print(f"   5 positions: Can open = {rm.can_open_new_position(5)}")
    
    # Test 7: Risk summary
    print("\n7. Testing risk summary:")
    summary = rm.get_risk_summary(balance=22000, equity=21500)
    for key, value in summary.items():
        if isinstance(value, float):
            print(f"   {key}: {value:.2f}")
        else:
            print(f"   {key}: {value}")
    
    print("\n✓ Risk Manager tested successfully")
