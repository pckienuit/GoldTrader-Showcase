"""
Adaptive M1 Gold Grid Bot - Basket Manager Module
Manages basket (cluster) profit calculations and closing
"""

import pandas as pd
from datetime import datetime
import config
import utils

logger = utils.setup_logging()


class BasketManager:
    """
    Basket Manager for profit-based cluster closing
    
    Features:
    1. Calculate combined P/L of all BUY or SELL positions
    2. Trigger basket close when target profit reached
    3. Support both percentage and pip-based targets
    """
    
    def __init__(self):
        self.logger = logger
    
    def calculate_basket_profit(self, positions, current_price):
        """
        Calculate total profit of all BUY and SELL positions separately
        
        positions: list of position dicts with 'type', 'price', 'volume'
        current_price: current market price
        
        Returns: dict with basket info for each direction
            {
                'BUY': {'profit_pips': X, 'profit_usd': Y, 'count': N, 'tickets': [...]},
                'SELL': {'profit_pips': X, 'profit_usd': Y, 'count': N, 'tickets': [...]}
            }
        """
        baskets = {
            'BUY': {'profit_pips': 0, 'profit_usd': 0, 'count': 0, 'tickets': [], 'positions': []},
            'SELL': {'profit_pips': 0, 'profit_usd': 0, 'count': 0, 'tickets': [], 'positions': []}
        }
        
        for pos in positions:
            entry = pos['price_open']
            volume = pos.get('volume', config.MIN_LOT_SIZE)
            pos_type = pos.get('type_name') or ('BUY' if pos['type'] == 0 else 'SELL')
            
            if pos_type not in ['BUY', 'SELL']:
                continue
            
            # Calculate profit in pips
            if pos_type == 'BUY':
                profit_pips = utils.price_to_pips(current_price - entry)
            else:  # SELL
                profit_pips = utils.price_to_pips(entry - current_price)
            
            # Calculate profit in USD
            pip_value = utils.calculate_pip_value_usd(volume)
            profit_usd = profit_pips * pip_value
            
            # Add to basket
            baskets[pos_type]['profit_pips'] += profit_pips
            baskets[pos_type]['profit_usd'] += profit_usd
            baskets[pos_type]['count'] += 1
            baskets[pos_type]['tickets'].append(pos.get('ticket', 'N/A'))
            baskets[pos_type]['positions'].append(pos)
        
        return baskets
    
    def check_basket_close_signal(self, positions, current_price, current_balance):
        """
        Check if any basket should be closed based on profit targets
        
        positions: list of position dicts
        current_price: current market price
        current_balance: current account balance
        
        Returns: dict or None
            {
                'basket_type': 'BUY' or 'SELL',
                'positions_to_close': [...],
                'total_profit_pips': X,
                'total_profit_usd': Y,
                'reason': 'pips_target' or 'percent_target'
            }
        """
        if not config.BASKET_PROFIT_ENABLED:
            return None
        
        baskets = self.calculate_basket_profit(positions, current_price)
        
        for basket_type, basket_data in baskets.items():
            # Skip if not enough positions
            if basket_data['count'] < config.BASKET_MIN_POSITIONS:
                continue
            
            # Skip if basket is in loss
            if basket_data['profit_pips'] <= 0:
                continue
            
            # Check pip target
            if basket_data['profit_pips'] >= config.BASKET_PROFIT_TARGET_PIPS:
                self.logger.info(
                    f"Basket close triggered ({basket_type}): "
                    f"{basket_data['profit_pips']:.1f} pips >= {config.BASKET_PROFIT_TARGET_PIPS} target"
                )
                return {
                    'basket_type': basket_type,
                    'positions_to_close': basket_data['positions'],
                    'tickets_to_close': basket_data['tickets'],
                    'total_profit_pips': basket_data['profit_pips'],
                    'total_profit_usd': basket_data['profit_usd'],
                    'reason': 'pips_target'
                }
            
            # Check percentage target
            profit_percent = (basket_data['profit_usd'] / current_balance) * 100
            if profit_percent >= config.BASKET_PROFIT_TARGET_PERCENT:
                self.logger.info(
                    f"Basket close triggered ({basket_type}): "
                    f"{profit_percent:.2f}% >= {config.BASKET_PROFIT_TARGET_PERCENT}% target"
                )
                return {
                    'basket_type': basket_type,
                    'positions_to_close': basket_data['positions'],
                    'tickets_to_close': basket_data['tickets'],
                    'total_profit_pips': basket_data['profit_pips'],
                    'total_profit_usd': basket_data['profit_usd'],
                    'reason': 'percent_target'
                }
        
        return None
    
    def get_basket_summary(self, positions, current_price, current_balance):
        """
        Get summary of current baskets for logging
        
        Returns: formatted string
        """
        baskets = self.calculate_basket_profit(positions, current_price)
        
        lines = ["Basket Summary:"]
        
        for basket_type, data in baskets.items():
            if data['count'] == 0:
                continue
            
            pct = (data['profit_usd'] / current_balance * 100) if current_balance > 0 else 0
            
            status = ""
            if data['count'] >= config.BASKET_MIN_POSITIONS:
                if data['profit_pips'] >= config.BASKET_PROFIT_TARGET_PIPS * 0.8:
                    status = " [NEAR TARGET]"
                elif data['profit_pips'] >= config.BASKET_PROFIT_TARGET_PIPS:
                    status = " [TARGET REACHED]"
            
            lines.append(
                f"  {basket_type}: {data['count']} positions, "
                f"{data['profit_pips']:+.1f} pips, "
                f"${data['profit_usd']:+.2f} ({pct:+.2f}%){status}"
            )
        
        return "\n".join(lines)


# ========================================
# MAIN - Test basket manager
# ========================================
if __name__ == "__main__":
    print("Testing Basket Manager...")
    
    # Create test positions
    test_positions = [
        {'type': 'BUY', 'price': 2000.0, 'volume': 0.1, 'ticket': 1001},
        {'type': 'BUY', 'price': 1995.0, 'volume': 0.1, 'ticket': 1002},
        {'type': 'BUY', 'price': 1990.0, 'volume': 0.1, 'ticket': 1003},
        {'type': 'SELL', 'price': 2010.0, 'volume': 0.1, 'ticket': 1004},
    ]
    
    current_price = 2025.0  # Price moved up significantly
    current_balance = 10000.0
    
    bm = BasketManager()
    
    # Test 1: Calculate basket profit
    print("\n1. Basket Profit Calculation:")
    baskets = bm.calculate_basket_profit(test_positions, current_price)
    for basket_type, data in baskets.items():
        print(f"   {basket_type}: {data['count']} positions, "
              f"{data['profit_pips']:+.1f} pips, ${data['profit_usd']:+.2f}")
    
    # Test 2: Check close signal
    print("\n2. Checking Close Signal:")
    signal = bm.check_basket_close_signal(test_positions, current_price, current_balance)
    if signal:
        print(f"   Signal: Close {signal['basket_type']} basket, "
              f"{signal['total_profit_pips']:.1f} pips profit, "
              f"Reason: {signal['reason']}")
    else:
        print("   No close signal")
    
    # Test 3: Basket summary
    print("\n3. Basket Summary:")
    print(bm.get_basket_summary(test_positions, current_price, current_balance))
    
    print("\n✓ Basket Manager tested successfully")
