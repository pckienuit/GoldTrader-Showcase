from datetime import datetime, timezone
import MetaTrader5 as mt5

mt5.initialize()
# create a timezone aware datetime
aware_dt = datetime.now(timezone.utc)
try:
    deals = mt5.history_deals_get(aware_dt, datetime.now())
    print("Success:", len(deals) if deals else 0)
except Exception as e:
    print("Exception with aware dt:", repr(e))

mt5.shutdown()
