from pathlib import Path
from pydantic import BaseModel
from typing import Optional
import yaml
from loguru import logger

class MT5Config(BaseModel):
    symbol: str
    timeframes: list[str]
    magic_number: int
    broker: str
    account_type: str
    # Account credentials — required to authorize when terminal is not pre-logged in.
    # Leave blank only if MT5 terminal is already manually logged in.
    login: Optional[int] = None
    password: Optional[str] = None
    server: Optional[str] = None

class RiskConfig(BaseModel):
    max_risk_per_trade_pct: float
    max_daily_drawdown_pct: float
    max_total_drawdown_pct: float
    max_concurrent_trades: int
    initial_balance: float

class SlTpConfig(BaseModel):
    atr_sl_multiplier: float
    atr_tp_multiplier: float
    trailing_stop_atr_multiplier: float
    breakeven_trigger_atr: float
    min_rr_ratio: float = 1.0

class DualMomentumConfig(BaseModel):
    enabled: bool
    timeframe: str
    ema_fast: int
    ema_slow: int
    rsi_period: int
    rsi_overbought_pct: float
    rsi_oversold_pct: float
    stoch_k: int
    stoch_d: int
    pullback_ema_distance_atr: float

class HfScalpingConfig(BaseModel):
    enabled: bool
    timeframe: str
    ema_fast: int
    ema_slow: int
    atr_period: int
    sl_atr_multiplier: float
    tp_atr_multiplier: float
    min_atr_filter_pct: float

class RangeFadeConfig(BaseModel):
    enabled: bool
    timeframe: str
    lookback_bars: int
    vwap_period: int
    bb_period: int
    bb_std: float
    resistance_touch_count: int
    support_touch_count: int
    session_filter: list[str]

class GridTradingConfig(BaseModel):
    enabled: bool
    grid_spacing_atr: float
    max_grid_levels: int
    lot_per_level_pct: float
    take_profit_atr: float
    max_drawdown_close_pct: float
    require_sideway: bool

class StrategiesConfig(BaseModel):
    dual_momentum: DualMomentumConfig
    hf_scalping: HfScalpingConfig
    range_fade: RangeFadeConfig
    grid_trading: GridTradingConfig

class AppConfig(BaseModel):
    mt5: MT5Config
    risk: RiskConfig
    sl_tp: SlTpConfig
    strategies: StrategiesConfig

class ConfigManager:
    def __init__(self, config_path: str = "config/settings.yaml"):
        self.config_path = Path(config_path)
        self.config: AppConfig | None = None
        self.load_config()

    def load_config(self) -> AppConfig:
        if not self.config_path.exists():
            logger.error(f"Config file not found: {self.config_path}")
            raise FileNotFoundError(f"Config file not found: {self.config_path}")

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            
            self.config = AppConfig(**data)
            logger.info("Configuration loaded and validated successfully.")
            return self.config
        except Exception as e:
            logger.error(f"Failed to load or validate config: {e}")
            raise

config_mgr = ConfigManager()
config = config_mgr.config
