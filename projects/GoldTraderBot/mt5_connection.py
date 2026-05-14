"""
Shared MT5 connection helpers.
"""

import logging
import MetaTrader5 as mt5

from config import MT5_LOGIN, MT5_PASSWORD, MT5_SERVER


def _get_logger(logger):
    return logger if logger is not None else logging.getLogger(__name__)


def connect_mt5(logger=None):
    """Initialize and login to MT5. Returns account_info on success."""
    logger = _get_logger(logger)
    logger.info(" Đang khởi tạo MT5...")

    if not mt5.initialize(timeout=30000):
        error = mt5.last_error()
        logger.error(f" MT5 initialization failed: {error}")
        logger.error(" Hãy kiểm tra: 1) MT5 terminal đã mở? 2) Đường dẫn MT5 đúng?")
        raise ConnectionError(f"MT5 initialization failed: {error}")

    logger.info(" MT5 initialized successfully")
    logger.info(f" Đang đăng nhập vào {MT5_SERVER}...")

    authorized = mt5.login(MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER, timeout=30000)
    if not authorized:
        error = mt5.last_error()
        logger.error(f" Login failed: {error}")
        logger.error(" Kiểm tra: 1) Thông tin đăng nhập 2) Server name 3) Kết nối mạng")
        mt5.shutdown()
        raise ConnectionError(f"Login failed: {error}")

    account_info = mt5.account_info()
    logger.info(f" Logged in - Account: {account_info.login} | Balance: ${account_info.balance:.2f}")

    terminal_info = mt5.terminal_info()
    if terminal_info is None:
        logger.warning(" Không thể lấy thông tin terminal")
    elif not terminal_info.trade_allowed:
        logger.error(" " + "=" * 60)
        logger.error(" AUTO TRADING CHƯA ĐƯỢC BẬT!")
        logger.error(" " + "=" * 60)
        logger.warning(" Cách bật Auto Trading trong MT5:")
        logger.warning("   1. Mở MT5 Terminal")
        logger.warning("   2. Nhấn nút 'AutoTrading' trên toolbar (biểu tượng tín hiệu)")
        logger.warning("   3. Hoặc nhấn tổ hợp phím: Ctrl + E")
        logger.warning("   4. Kiểm tra góc trên bên phải có biểu tượng xanh")
        logger.error(" " + "=" * 60)
        mt5.shutdown()
        raise ConnectionError("Auto Trading is disabled. Please enable it in MT5 Terminal.")
    else:
        logger.info(" Auto Trading: ENABLED")

    return account_info


def disconnect_mt5(logger=None):
    """Shutdown MT5 connection."""
    logger = _get_logger(logger)
    mt5.shutdown()
    logger.info(" MT5 connection closed")
