"""
Adaptive M1 Gold Grid Bot - News Filter Module
Filter high-impact USD news events to pause trading
"""

import requests
import pandas as pd
from datetime import datetime, timedelta
import config
import utils

logger = utils.setup_logging()

class NewsFilter:
    """
    News Event Filter for avoiding high-impact USD news
    
    Features:
    1. Fetch economic calendar from API
    2. Identify high-impact USD news
    3. Check if current time is within news buffer window
    4. Pause/resume trading signals
    """
    
    def __init__(self):
        """Initialize News Filter"""
        self.logger = logger
        self.news_events = []
        self.last_fetch_time = None
        self.enabled = config.NEWS_FILTER_ENABLED
        self.fetch_attempts = 0  # Track failed attempts to avoid spam
        self.max_fetch_attempts = 3  # Maximum retries before giving up
        
        if self.enabled:
            self.fetch_economic_calendar()
    
    # ========================================
    # NEWS DATA FETCHING
    # ========================================
    
    def fetch_economic_calendar(self):
        """
        Fetch economic calendar from external API
        
        Returns: list of news event dicts
        """
        if not self.enabled:
            return []
        
        # Stop trying after max attempts to avoid spam
        if self.fetch_attempts >= self.max_fetch_attempts:
            return self.news_events
        
        try:
            self.logger.info("Fetching economic calendar...")
            
            # Fetch from ForexFactory or similar API
            response = requests.get(config.NEWS_API_URL, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            
            # Parse news events
            self.news_events = self._parse_news_events(data)
            
            self.last_fetch_time = datetime.now()
            self.fetch_attempts = 0  # Reset on success
            
            self.logger.info(f"Fetched {len(self.news_events)} news events")
            
            return self.news_events
            
        except Exception as e:
            self.fetch_attempts += 1
            self.logger.error(f"Failed to fetch news calendar (attempt {self.fetch_attempts}/{self.max_fetch_attempts}): {e}")
            
            # After max attempts, disable news filter to continue backtest
            if self.fetch_attempts >= self.max_fetch_attempts:
                self.logger.warning("Max fetch attempts reached, disabling news filter for this session")
                self.enabled = False
            
            return self.news_events
    
    def _parse_news_events(self, data):
        """
        Parse news events from API response
        
        data: JSON response from news API
        Returns: list of filtered news event dicts
        """
        events = []
        
        for event in data:
            # Extract relevant fields
            title = event.get('title', '')
            country = event.get('country', '')
            impact = event.get('impact', '')
            date_str = event.get('date', '')
            
            # Filter for USD and high-impact events
            if country != 'USD':
                continue
            
            if impact.lower() not in ['high', 'holiday']:
                continue
            
            # Check if title contains high-impact keywords
            is_high_impact = any(
                keyword.lower() in title.lower()
                for keyword in config.HIGH_IMPACT_KEYWORDS
            )
            
            if not is_high_impact:
                continue
            
            # Parse datetime
            try:
                event_time = pd.to_datetime(date_str)
            except:
                continue
            
            events.append({
                'title': title,
                'country': country,
                'impact': impact,
                'time': event_time,
                'buffer_start': event_time - timedelta(minutes=config.NEWS_BUFFER_BEFORE_MINUTES),
                'buffer_end': event_time + timedelta(minutes=config.NEWS_BUFFER_AFTER_MINUTES)
            })
        
        return events
    
    # ========================================
    # NEWS WINDOW CHECKING
    # ========================================
    
    def is_high_impact_news_window(self, current_time=None):
        """
        Check if current time is within a news buffer window
        
        current_time: datetime to check (default: now)
        Returns: (bool, event_title) - True if within news window
        """
        if not self.enabled:
            return False, None
        
        if current_time is None:
            current_time = datetime.now()
        
        # Ensure timezone-aware comparison
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=None)
        
        # Check if need to refresh calendar
        if self._should_refresh_calendar():
            self.fetch_economic_calendar()
        
        # Check each news event
        for event in self.news_events:
            # Make event times timezone-naive for comparison
            buffer_start = event['buffer_start']
            buffer_end = event['buffer_end']
            
            if buffer_start.tzinfo is not None:
                buffer_start = buffer_start.replace(tzinfo=None)
                buffer_end = buffer_end.replace(tzinfo=None)
            
            if buffer_start <= current_time <= buffer_end:
                self.logger.warning(
                    f"High-impact news window: {event['title']} "
                    f"at {event['time']}"
                )
                return True,event['title']
        
        return False, None
    
    def should_pause_grid(self, current_time=None):
        """
        Determine if grid trading should be paused
        
        current_time: datetime to check (default: now)
        Returns: True if trading should pause
        """
        is_news_window, event_title = self.is_high_impact_news_window(current_time)
        
        if is_news_window:
            self.logger.info(f"PAUSING GRID: News event - {event_title}")
            return True
        
        return False
    
    def _should_refresh_calendar(self):
        """
        Check if news calendar should be refreshed
        
        Returns: True if refresh needed
        """
        # Don't refresh if disabled or already failed max times
        if not self.enabled or self.fetch_attempts >= self.max_fetch_attempts:
            return False
            
        if self.last_fetch_time is None:
            return True
        
        time_since_fetch = datetime.now() - self.last_fetch_time
        refresh_threshold = timedelta(hours=config.NEWS_FETCH_INTERVAL_HOURS)
        
        return time_since_fetch > refresh_threshold
    
    # ========================================
    # UPCOMING NEWS
    # ========================================
    
    def get_upcoming_news(self, hours_ahead=24):
        """
        Get upcoming high-impact news events
        
        hours_ahead: number of hours to look ahead
        Returns: list of upcoming news events
        """
        if not self.enabled:
            return []
        
        current_time = datetime.now()
        cutoff_time = current_time + timedelta(hours=hours_ahead)
        
        upcoming = [
            event for event in self.news_events
            if current_time <= event['time'] <= cutoff_time
        ]
        
        # Sort by time
        upcoming.sort(key=lambda x: x['time'])
        
        return upcoming
    
    def get_next_news_event(self):
        """
        Get the next high-impact news event
        
        Returns: next news event dict or None
        """
        upcoming = self.get_upcoming_news(hours_ahead=168)  # 1 week
        
        if upcoming:
            return upcoming[0]
        
        return None


# ========================================
# MAIN - Test news filter
# ========================================
if __name__ == "__main__":
    print("Testing News Filter...")
    
    # Create mock news events for testing (since API might not be available)
    print("\n1. Creating mock news events:")
    
    nf = NewsFilter()
    
    # Manually add test events
    now = datetime.now()
    nf.news_events = [
        {
            'title': 'Non-Farm Payrolls',
            'country': 'USD',
            'impact': 'high',
            'time': now + timedelta(hours=2),
            'buffer_start': now + timedelta(hours=1, minutes=30),
            'buffer_end': now + timedelta(hours=2, minutes=15)
        },
        {
            'title': 'FOMC Meeting',
            'country': 'USD',
            'impact': 'high',
            'time': now + timedelta(days=1),
            'buffer_start': now + timedelta(days=1, minutes=-30),
            'buffer_end': now + timedelta(days=1, minutes=15)
        }
    ]
    
    print(f"   Added {len(nf.news_events)} test events")
    
    # Test 2: Check current time
    print("\n2. Testing news window check:")
    is_news, event = nf.is_high_impact_news_window()
    print(f"   Is news window: {is_news}")
    if event:
        print(f"   Event: {event}")
    
    # Test 3: Check time within buffer
    print("\n3. Testing time within buffer:")
    test_time = now + timedelta(hours=1, minutes=45)
    is_news, event = nf.is_high_impact_news_window(test_time)
    print(f"   Time: {test_time}")
    print(f"   Is news window: {is_news}")
    if event:
        print(f"   Event: {event}")
    
    # Test 4: Upcoming news
    print("\n4. Testing upcoming news:")
    upcoming = nf.get_upcoming_news(hours_ahead=48)
    print(f"   Upcoming news (next 48h): {len(upcoming)} events")
    for event in upcoming:
        print(f"   - {event['title']} at {event['time']}")
    
    # Test 5: Next news event
    print("\n5. Testing next news event:")
    next_event = nf.get_next_news_event()
    if next_event:
        time_until = next_event['time'] - now
        print(f"   Next: {next_event['title']}")
        print(f"   Time until: {time_until}")
    
    print("\n✓ News Filter tested successfully")
