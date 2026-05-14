"""
Helper functions để tự động phát hiện timezone
"""

import datetime
from datetime import timezone

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

try:
    import pytz
    PYTZ_AVAILABLE = True
except ImportError:
    PYTZ_AVAILABLE = False


def get_system_timezone():
    """
    Phương pháp 1: Lấy timezone từ hệ thống local
    
    Returns:
        str: Timezone name (ví dụ: 'Asia/Ho_Chi_Minh', 'Asia/Bangkok')
        int: UTC offset in hours (ví dụ: +7)
    """
    try:
        # Lấy local timezone
        local_tz = datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo
        
        # Tính UTC offset
        utc_offset = local_tz.utcoffset(datetime.datetime.now())
        offset_hours = int(utc_offset.total_seconds() / 3600)
        
        # Lấy timezone name
        tz_name = local_tz.tzname(datetime.datetime.now())
        
        return tz_name, offset_hours
    except Exception as e:
        print(f"Error getting system timezone: {e}")
        return "Unknown", 7  # Default to UTC+7 (Vietnam)


def get_timezone_from_ip():
    """
    Phương pháp 2: Lấy timezone từ IP geolocation (cần internet)
    
    Sử dụng API miễn phí ipapi.co để xác định vị trí
    
    Returns:
        dict: {
            'timezone': 'Asia/Ho_Chi_Minh',
            'utc_offset': '+07:00',
            'country': 'VN',
            'city': 'Ho Chi Minh City',
            'latitude': 10.8231,
            'longitude': 106.6297
        }
    """
    if not REQUESTS_AVAILABLE:
        print("requests library not available, skipping geolocation")
        return None
    
    try:
        # Gọi API ipapi.co (free, không cần API key)
        response = requests.get('https://ipapi.co/json/', timeout=5)
        
        if response.status_code == 200:
            data = response.json()
            
            result = {
                'timezone': data.get('timezone', 'Asia/Ho_Chi_Minh'),
                'utc_offset': data.get('utc_offset', '+07:00'),
                'country': data.get('country_code', 'VN'),
                'city': data.get('city', 'Unknown'),
                'latitude': data.get('latitude', 0),
                'longitude': data.get('longitude', 0),
            }
            
            return result
        else:
            print(f"Failed to get geolocation: HTTP {response.status_code}")
            return None
    except requests.exceptions.RequestException as e:
        print(f"Error fetching geolocation: {e}")
        return None
    except Exception as e:
        print(f"Unexpected error: {e}")
        return None


def parse_utc_offset(offset_str):
    """
    Chuyển đổi UTC offset string thành hours
    
    Args:
        offset_str: '+07:00', '-05:00', etc.
    
    Returns:
        int: Offset in hours (7, -5, etc.)
    """
    try:
        sign = 1 if offset_str[0] == '+' else -1
        hours = int(offset_str[1:3])
        return sign * hours
    except:
        return 7  # Default UTC+7


def get_current_timezone_info():
    """
    Hàm tổng hợp: Thử lấy timezone từ IP, nếu fail thì dùng system timezone
    
    Returns:
        dict: {
            'timezone_name': 'Asia/Ho_Chi_Minh',
            'utc_offset_hours': 7,
            'country': 'VN',
            'source': 'geolocation' hoặc 'system'
        }
    """
    # Thử lấy từ IP geolocation trước
    geo_info = get_timezone_from_ip()
    
    if geo_info:
        return {
            'timezone_name': geo_info['timezone'],
            'utc_offset_hours': parse_utc_offset(geo_info['utc_offset']),
            'country': geo_info['country'],
            'city': geo_info['city'],
            'latitude': geo_info['latitude'],
            'longitude': geo_info['longitude'],
            'source': 'geolocation'
        }
    
    # Fallback: Lấy từ system
    tz_name, offset_hours = get_system_timezone()
    
    return {
        'timezone_name': tz_name,
        'utc_offset_hours': offset_hours,
        'country': 'Unknown',
        'city': 'Unknown',
        'source': 'system'
    }


def convert_time_to_timezone(utc_time, target_timezone='Asia/Ho_Chi_Minh'):
    """
    Chuyển đổi thời gian UTC sang timezone cụ thể
    
    Args:
        utc_time: datetime object (UTC)
        target_timezone: Timezone name
    
    Returns:
        datetime: Thời gian đã chuyển đổi
    """
    if not PYTZ_AVAILABLE:
        print("pytz library not available, returning UTC time")
        return utc_time
    
    try:
        target_tz = pytz.timezone(target_timezone)
        return utc_time.astimezone(target_tz)
    except Exception as e:
        print(f"Error converting timezone: {e}")
        return utc_time


def get_adjusted_session_hours(base_timezone_offset=7):
    """
    Tính toán session hours đã điều chỉnh dựa trên timezone hiện tại
    
    Config mặc định được thiết kế cho UTC+7 (Vietnam):
    - PEAK_HOURS: 14:00-23:00 (London + NY session)
    - ASIAN_SESSION: 6:00-14:00 (Tokyo + Sydney session)
    - BLACKOUT: 4:00-6:00 (Bank transition)
    
    Args:
        base_timezone_offset: Timezone offset mà config được thiết kế (default: 7 = UTC+7)
    
    Returns:
        dict: {
            'peak_hours_start': 14,
            'peak_hours_end': 23,
            'asian_session_start': 6,
            'asian_session_end': 14,
            'blackout_start': 4,
            'blackout_end': 6,
            'timezone_info': {...},
            'adjustment_needed': True/False
        }
    """
    # Lấy timezone hiện tại
    tz_info = get_current_timezone_info()
    current_offset = tz_info['utc_offset_hours']
    
    # Tính khoảng điều chỉnh
    offset_diff = base_timezone_offset - current_offset
    
    # Session hours mặc định (UTC+7)
    default_sessions = {
        'peak_hours_start': 14,
        'peak_hours_end': 23,
        'asian_session_start': 6,
        'asian_session_end': 14,
        'blackout_start': 4,
        'blackout_end': 6,
    }
    
    # Điều chỉnh nếu cần
    if offset_diff != 0:
        adjusted_sessions = {
            'peak_hours_start': default_sessions['peak_hours_start'] - offset_diff,
            'peak_hours_end': default_sessions['peak_hours_end'] - offset_diff,
            'asian_session_start': default_sessions['asian_session_start'] - offset_diff,
            'asian_session_end': default_sessions['asian_session_end'] - offset_diff,
            'blackout_start': default_sessions['blackout_start'] - offset_diff,
            'blackout_end': default_sessions['blackout_end'] - offset_diff,
        }
        
        # Xử lý wrap-around (nếu < 0 hoặc >= 24)
        for key in adjusted_sessions:
            adjusted_sessions[key] = adjusted_sessions[key] % 24
        
        adjusted_sessions['timezone_info'] = tz_info
        adjusted_sessions['adjustment_needed'] = True
        adjusted_sessions['offset_diff'] = offset_diff
        
        return adjusted_sessions
    else:
        default_sessions['timezone_info'] = tz_info
        default_sessions['adjustment_needed'] = False
        default_sessions['offset_diff'] = 0
        return default_sessions


def apply_timezone_adjustment_to_config():
    """
    Áp dụng timezone adjustment vào config variables
    
    Usage trong main.py:
        from timezone_helper import apply_timezone_adjustment_to_config
        
        # Sau khi import config
        adjusted = apply_timezone_adjustment_to_config()
        if adjusted['adjustment_needed']:
            PEAK_HOURS_START = adjusted['peak_hours_start']
            PEAK_HOURS_END = adjusted['peak_hours_end']
            # ... etc
    
    Returns:
        dict: Session hours đã điều chỉnh
    """
    return get_adjusted_session_hours()


if __name__ == "__main__":
    # Test
    print("=" * 60)
    print("TIMEZONE DETECTION TEST")
    print("=" * 60)
    
    # Test hàm tổng hợp
    tz_info = get_current_timezone_info()
    
    print(f"\n[Timezone Information]")
    print(f"  Source: {tz_info['source']}")
    print(f"  Timezone: {tz_info['timezone_name']}")
    print(f"  UTC Offset: {tz_info['utc_offset_hours']:+d} hours")
    
    if tz_info['source'] == 'geolocation':
        print(f"  Country: {tz_info['country']}")
        print(f"  City: {tz_info['city']}")
        print(f"  Coordinates: {tz_info['latitude']:.4f}, {tz_info['longitude']:.4f}")
    
    # Hiển thị thời gian hiện tại
    current_time = datetime.datetime.now()
    print(f"\n[Current Local Time]: {current_time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    # Gợi ý config
    print(f"\n[Suggested Config]:")
    
    offset = tz_info['utc_offset_hours']
    if offset == 7:
        print(f"  - Ban dang o UTC+7 (Viet Nam)")
        print(f"  - Giu nguyen config hien tai (PEAK_HOURS 14-23, ASIAN_SESSION 6-14)")
    else:
        print(f"  - Ban dang o UTC{offset:+d}")
        print(f"  - Dieu chinh cac session hours:")
        print(f"    PEAK_HOURS_START = {14 - (7 - offset)}")
        print(f"    PEAK_HOURS_END = {23 - (7 - offset)}")
        print(f"    ASIAN_SESSION_START = {6 - (7 - offset)}")
        print(f"    ASIAN_SESSION_END = {14 - (7 - offset)}")
