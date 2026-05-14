import sqlite3
import pandas as pd
from datetime import datetime, timezone, timedelta
from loguru import logger
from typing import Dict, Any

class PerformanceTracker:
    def __init__(self, db_path: str = "performance.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        """Initialize SQLite database for tracking strategy performance."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS trades (
                        ticket INTEGER PRIMARY KEY,
                        strategy_name TEXT,
                        market_state TEXT,
                        open_time TEXT,
                        close_time TEXT,
                        profit FLOAT,
                        is_win BOOLEAN
                    )
                """)
                conn.commit()
        except Exception as e:
            logger.error(f"Failed to initialize performance DB: {e}")

    def log_trade(self, ticket: int, strategy_name: str, market_state: str, 
                  profit: float, open_time: str, close_time: str) -> bool:
        """Log a closed trade into the database. Returns True if a new record was inserted."""
        try:
            is_win = profit > 0
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                # Check if exists
                exists = cursor.execute("SELECT 1 FROM trades WHERE ticket = ?", (ticket,)).fetchone()
                if exists:
                    return False
                    
                cursor.execute("""
                    INSERT INTO trades 
                    (ticket, strategy_name, market_state, open_time, close_time, profit, is_win)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (ticket, strategy_name, market_state, open_time, close_time, profit, is_win))
                conn.commit()
            logger.debug(f"Logged new trade {ticket} for {strategy_name} -> Profit: {profit}")
            return True
        except Exception as e:
            logger.error(f"Failed to log trade {ticket}: {e}")
            return False

    def get_recent_performance(self, limit: int = 50) -> pd.DataFrame:
        """Get the most recent N trades for analysis."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                df = pd.read_sql_query(f"""
                    SELECT * FROM trades 
                    ORDER BY close_time DESC 
                    LIMIT {limit}
                """, conn)
            return df
        except Exception as e:
            logger.error(f"Failed to get recent performance: {e}")
            return pd.DataFrame()

    def get_strategy_stats(self, strategy_name: str, market_state: str = None) -> Dict[str, Any]:
        """Calculate win rate and profit factor for a specific strategy."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                query = "SELECT profit, is_win FROM trades WHERE strategy_name = ?"
                params = [strategy_name]
                
                if market_state:
                    query += " AND market_state = ?"
                    params.append(market_state)
                    
                df = pd.read_sql_query(query, conn, params=params)
                
            if df.empty:
                return {"win_rate": 0.0, "total_trades": 0, "profit_factor": 0.0}
                
            wins = df['is_win'].sum()
            total = len(df)
            
            gross_profit = df[df['profit'] > 0]['profit'].sum()
            gross_loss = abs(df[df['profit'] < 0]['profit'].sum())
            
            pf = gross_profit / gross_loss if gross_loss > 0 else float('inf')
            if gross_loss == 0 and gross_profit == 0:
                pf = 0.0
                
            return {
                "win_rate": float(wins / total),
                "total_trades": int(total),
                "profit_factor": float(pf)
            }
        except Exception as e:
            logger.error(f"Failed to get strategy stats: {e}")
            return {"win_rate": 0.0, "total_trades": 0, "profit_factor": 0.0}

    def get_last_logged_time(self) -> datetime:
        """
        Return the close_time of the most recently logged trade.
        Falls back to 30 days ago if DB is empty — catches up on first run.
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute(
                    "SELECT MAX(close_time) FROM trades"
                ).fetchone()
            if row and row[0]:
                return datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc)
        except Exception as e:
            logger.error(f"Failed to get last logged time: {e}")

        # Default: look back 30 days to catch any existing trades on first boot
        return datetime.now(timezone.utc) - timedelta(days=30)

    def sync_closed_trades(self, connector, magic: int, market_state: str = "unknown") -> int:
        """
        Scan MT5 deal history for closed trades not yet in the DB and log them.

        Args:
            connector:    MT5Connector instance (provides get_closed_deals)
            magic:        Bot magic number to filter deals
            market_state: Current market state string — used as best-effort label
                          since the exact state at trade open is not stored by MT5.

        Returns:
            Number of new trades logged.
        """
        since_dt = self.get_last_logged_time()
        deals = connector.get_closed_deals(since_dt, magic)

        if not deals:
            return 0

        logged = 0
        for deal in deals:
            close_time_str = datetime.fromtimestamp(deal.time, tz=timezone.utc).isoformat()

            # Use the order comment as strategy name (set by OrderExecutor)
            strategy_name = deal.comment.strip() if deal.comment else "Unknown"

            # The open_time is not directly in the closing deal — we approximate
            # it by fetching from history_orders if available, else use close_time
            open_time_str = close_time_str  # safe fallback

            is_new = self.log_trade(
                ticket=deal.order,        # order ticket (position origin)
                strategy_name=strategy_name,
                market_state=market_state,
                profit=deal.profit,
                open_time=open_time_str,
                close_time=close_time_str,
            )
            if is_new:
                logged += 1

        if logged:
            logger.info(f"Synced {logged} new closed trade(s) to performance DB.")

        return logged
