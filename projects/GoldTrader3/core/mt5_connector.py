import MetaTrader5 as mt5
from loguru import logger
import pandas as pd
import time
from core.config_manager import config

class MT5Connector:
    def __init__(self):
        self.symbol = config.mt5.symbol
        self.magic = config.mt5.magic_number
        self.is_connected = False

    def connect(self) -> bool:
        """Connects to MT5 terminal and initializes symbol."""
        logger.info("Attempting to connect to MetaTrader5...")

        # Build kwargs — only pass credentials if they are configured
        init_kwargs: dict = {}
        mt5_cfg = config.mt5
        if mt5_cfg.login and mt5_cfg.password and mt5_cfg.server:
            init_kwargs["login"]    = mt5_cfg.login
            init_kwargs["password"] = mt5_cfg.password
            init_kwargs["server"]   = mt5_cfg.server
            logger.info(f"Authenticating as account {mt5_cfg.login} on {mt5_cfg.server}...")
        else:
            logger.warning(
                "mt5.login / mt5.password / mt5.server not set in settings.yaml. "
                "Using currently active MT5 terminal session (manual login required)."
            )

        if not mt5.initialize(**init_kwargs):
            err = mt5.last_error()
            logger.error(
                f"MT5 initialize() failed, error code = {err}. "
                "Ensure MT5 is running AND credentials are correct in config/settings.yaml."
            )
            return False

        logger.info(f"Connected to MT5, version: {mt5.version()}")

        # Select symbol
        if not mt5.symbol_select(self.symbol, True):
            logger.error(f"Failed to select symbol {self.symbol}")
            mt5.shutdown()
            return False

        logger.info(f"Symbol {self.symbol} selected successfully.")
        self.is_connected = True
        return True

    def disconnect(self):
        """Disconnects from MT5 properly."""
        if self.is_connected:
            mt5.shutdown()
            self.is_connected = False
            logger.info("Disconnected from MT5.")

    def ensure_connection(self) -> bool:
        """Watchdog method to reconnect if connection drops. True if OK."""
        # mt5.terminal_info() returns None if disconnected
        terminal_info = mt5.terminal_info()
        if terminal_info is None:
            logger.warning("MT5 connection lost! Attempting to reconnect...")
            self.is_connected = False
            return self.connect()
        return True

    def _convert_timeframe(self, tf_string: str):
        """Convert 'M1', 'M5', etc. to MT5 TIMEFRAME constants."""
        mapping = {
            "M1": mt5.TIMEFRAME_M1,
            "M5": mt5.TIMEFRAME_M5,
            "M15": mt5.TIMEFRAME_M15,
            "H1": mt5.TIMEFRAME_H1,
        }
        return mapping.get(tf_string.upper(), mt5.TIMEFRAME_M1)

    def get_market_data(self, timeframe: str, num_bars: int = 1000) -> pd.DataFrame | None:
        """Fetch OLHC data from MT5 for the specified timeframe."""
        if not self.ensure_connection():
            return None

        tf = self._convert_timeframe(timeframe)
        rates = mt5.copy_rates_from_pos(self.symbol, tf, 0, num_bars)
        
        if rates is None or len(rates) == 0:
            logger.error(f"Failed to get rates for {self.symbol} on {timeframe}")
            return None
            
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        
        # Đổi tên cột tick_volume thành volume để đồng bộ với BacktestEngine và Indicators
        if 'tick_volume' in df.columns and 'volume' not in df.columns:
            df.rename(columns={'tick_volume': 'volume'}, inplace=True)
            
        return df

    def get_tick(self):
        """Fetch latest tick for spread and current price analysis."""
        if not self.ensure_connection():
            return None
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            logger.error(f"Failed to get tick for {self.symbol}")
            return None
        return tick

    def get_closed_deals(self, since_dt, magic: int) -> list:
        """
        Fetch closed deals (DEAL_ENTRY_OUT) for the bot's magic number
        since a given datetime.

        Returns a list of MT5 TradeDeal namedtuples. Each deal contains:
          .ticket, .order, .time (unix), .type, .entry, .symbol,
          .volume, .price, .profit, .comment
        """
        if not self.ensure_connection():
            return []

        deals = mt5.history_deals_get(since_dt, pd.Timestamp.now().to_pydatetime())
        if deals is None or len(deals) == 0:
            return []

        # DEAL_ENTRY_OUT = 1 (position close)
        # Filter by our magic number and only closing entries on our symbol
        closed = [
            d for d in deals
            if d.magic == magic
            and d.entry == mt5.DEAL_ENTRY_OUT
            and d.symbol == self.symbol
        ]
        return closed
