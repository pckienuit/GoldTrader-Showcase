import sys
from pathlib import Path
from loguru import logger

# Absolute path relative to this file's location (project root/logs/)
# Ensures logs are always created in the correct location regardless of cwd.
LOGS_DIR = Path(__file__).parent.parent / "logs"
LOGS_DIR.mkdir(exist_ok=True)

# Remove default logger
logger.remove()

# Add console logger
logger.add(
    sys.stderr,
    format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    level="INFO",
)

# Add file logger with rotation and compression
# Good for VPS running 24/5
logger.add(
    LOGS_DIR / "goldtrader_{time:YYYY-MM-DD}.log",
    rotation="00:00",      # New file every day at midnight
    retention="30 days",   # Keep logs for 30 days
    compression="zip",     # Compress old logs
    format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}",
    level="DEBUG",
)

def get_logger(name: str):
    return logger.bind(module=name)
