"""Tests for PerformanceTracker.sync_closed_trades() and get_last_logged_time()."""
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock
import pytest

from learning.performance_tracker import PerformanceTracker


@pytest.fixture
def tracker(tmp_path):
    return PerformanceTracker(db_path=str(tmp_path / "test_perf.db"))


def _make_deal(ticket=1001, order=2001, time_unix=None, profit=10.0, comment="Dual Momentum"):
    """Helper: create a mock MT5 deal object."""
    deal = MagicMock()
    deal.ticket = ticket
    deal.order = order
    deal.time = time_unix or int(datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc).timestamp())
    deal.profit = profit
    deal.comment = comment
    return deal


# ------------------------------------------------------------------ #
# get_last_logged_time                                                 #
# ------------------------------------------------------------------ #

def test_get_last_logged_time_empty_db(tracker):
    """Empty DB must return ~30 days ago (within a 5-second tolerance)."""
    result = tracker.get_last_logged_time()
    expected = datetime.now(timezone.utc) - timedelta(days=30)
    delta = abs((result - expected).total_seconds())
    assert delta < 5, f"Expected ~30 days ago, got {result}"


def test_get_last_logged_time_with_trades(tracker):
    """After logging a trade, last logged time must match its close_time."""
    close_iso = "2026-03-10T10:00:00+00:00"
    tracker.log_trade(
        ticket=1, strategy_name="HF Scalping", market_state="volatile",
        profit=5.0, open_time=close_iso, close_time=close_iso,
    )
    result = tracker.get_last_logged_time()
    assert result == datetime(2026, 3, 10, 10, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------ #
# sync_closed_trades                                                   #
# ------------------------------------------------------------------ #

def test_sync_no_deals(tracker):
    """When connector returns no deals, sync must log 0 trades."""
    connector = MagicMock()
    connector.get_closed_deals.return_value = []

    count = tracker.sync_closed_trades(connector, magic=303030)
    assert count == 0


def test_sync_logs_new_deals(tracker):
    """New deals returned by connector must be inserted into the DB."""
    deal = _make_deal(ticket=1001, order=2001, profit=15.0, comment="Range Fade")
    connector = MagicMock()
    connector.get_closed_deals.return_value = [deal]

    count = tracker.sync_closed_trades(connector, magic=303030, market_state="ranging")

    assert count == 1
    df = tracker.get_recent_performance(limit=10)
    assert len(df) == 1
    assert df.iloc[0]["profit"] == 15.0
    assert df.iloc[0]["strategy_name"] == "Range Fade"
    assert df.iloc[0]["market_state"] == "ranging"
    assert df.iloc[0]["is_win"] == 1


def test_sync_skips_already_logged(tracker):
    """A deal already in DB (same order ticket) must not create a duplicate."""
    deal = _make_deal(ticket=1001, order=2001, profit=10.0)
    connector = MagicMock()
    connector.get_closed_deals.return_value = [deal]

    # First sync
    tracker.sync_closed_trades(connector, magic=303030)
    # Second sync with same deal — INSERT OR REPLACE means same ticket → no new row
    tracker.sync_closed_trades(connector, magic=303030)

    df = tracker.get_recent_performance(limit=10)
    assert len(df) == 1, "Duplicate deal must not create a second row"


def test_sync_multiple_deals(tracker):
    """Multiple deals must all be logged correctly."""
    deals = [
        _make_deal(ticket=100 + i, order=200 + i, profit=float(i * 5), comment="HF Scalping")
        for i in range(5)
    ]
    connector = MagicMock()
    connector.get_closed_deals.return_value = deals

    count = tracker.sync_closed_trades(connector, magic=303030)

    assert count == 5
    df = tracker.get_recent_performance(limit=10)
    assert len(df) == 5


def test_sync_uses_last_logged_time_as_since(tracker):
    """sync_closed_trades must pass last_logged_time to connector.get_closed_deals."""
    close_iso = "2026-03-15T08:00:00+00:00"
    tracker.log_trade(
        ticket=999, strategy_name="Dual Momentum", market_state="strong_trend",
        profit=20.0, open_time=close_iso, close_time=close_iso,
    )
    connector = MagicMock()
    connector.get_closed_deals.return_value = []

    tracker.sync_closed_trades(connector, magic=303030)

    called_since = connector.get_closed_deals.call_args[0][0]
    expected_since = datetime(2026, 3, 15, 8, 0, tzinfo=timezone.utc)
    assert called_since == expected_since
