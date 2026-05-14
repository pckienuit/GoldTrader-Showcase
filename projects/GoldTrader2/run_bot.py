"""
RUN BOT WRAPPER - Giải quyết vấn đề console treo trên Windows

Tính năng:
1. Tắt Quick Edit Mode để tránh console bị freeze khi click chuột
2. Tự động khởi động lại bot nếu bị crash/hang
3. Giới hạn memory và cleanup định kỳ
4. Log watchdog để phát hiện bot bị treo
"""

import subprocess
import sys
import time
import ctypes
import os
from datetime import datetime
import threading
import signal
import gc

# ========================================
# CONFIGURATION
# ========================================
MAX_RESTART_ATTEMPTS = 10          # Số lần restart tối đa
RESTART_COOLDOWN = 60              # Chờ 60 giây trước khi restart
WATCHDOG_TIMEOUT = 300             # Bot bị coi là treo nếu không có output trong 5 phút
ENABLE_QUICK_EDIT_FIX = True       # Tắt Quick Edit Mode
ENABLE_AUTO_RESTART = True         # Bật tự động restart
MEMORY_CLEANUP_INTERVAL = 3600     # Cleanup memory mỗi 1 giờ

# ========================================
# EXIT CODES (must match main.py)
# ========================================
EXIT_CODE_SUCCESS = 0              # Normal exit, no restart needed
EXIT_CODE_ERROR = 1                # Error occurred, restart recommended
EXIT_CODE_EQUITY_STOP = 10         # Equity stop triggered, NO restart
EXIT_CODE_USER_STOP = 11           # User initiated stop (Ctrl+C), NO restart
EXIT_CODE_INTENTIONAL = 12         # Bot intentionally stopped, NO restart
EXIT_CODE_MT5_CONNECTION = 20      # MT5 connection lost, restart recommended
EXIT_CODE_CRASH = 99               # Unexpected crash, restart recommended

# Exit codes that should NOT trigger a restart
NO_RESTART_EXIT_CODES = {
    EXIT_CODE_SUCCESS,      # Normal completion
    EXIT_CODE_EQUITY_STOP,  # Equity stop - intentional shutdown
    EXIT_CODE_USER_STOP,    # User pressed Ctrl+C
    EXIT_CODE_INTENTIONAL,  # Bot intentionally stopped
}


def disable_quick_edit():
    """
    Tắt Quick Edit Mode của Windows Console.
    Đây là nguyên nhân chính khiến console bị freeze khi click chuột.
    """
    try:
        # Windows kernel32 API
        kernel32 = ctypes.windll.kernel32
        
        # Get console handle
        # STD_INPUT_HANDLE = -10
        handle = kernel32.GetStdHandle(-10)
        
        # Get current console mode
        mode = ctypes.c_ulong()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        
        # ENABLE_QUICK_EDIT_MODE = 0x0040
        # ENABLE_EXTENDED_FLAGS = 0x0080
        # Tắt Quick Edit và bật Extended Flags
        new_mode = (mode.value & ~0x0040) | 0x0080
        kernel32.SetConsoleMode(handle, new_mode)
        
        print("[FIX] Đã tắt Quick Edit Mode - console sẽ không bị freeze khi click chuột")
        return True
        
    except Exception as e:
        print(f"[WARNING] Không thể tắt Quick Edit Mode: {e}")
        return False


def set_console_title(title):
    """Đặt tiêu đề console window"""
    try:
        ctypes.windll.kernel32.SetConsoleTitleW(title)
    except:
        pass


def memory_cleanup():
    """Force garbage collection để giải phóng memory"""
    gc.collect()


class BotWatchdog:
    """
    Theo dõi bot và phát hiện khi bị treo.
    Nếu không có output trong WATCHDOG_TIMEOUT giây, coi như bot bị treo.
    """
    
    def __init__(self, timeout=WATCHDOG_TIMEOUT):
        self.timeout = timeout
        self.last_activity = time.time()
        self.is_running = True
        self.process = None
        
    def update_activity(self):
        """Ghi nhận hoạt động mới từ bot"""
        self.last_activity = time.time()
        
    def is_hung(self):
        """Kiểm tra bot có bị treo không"""
        return (time.time() - self.last_activity) > self.timeout
        
    def stop(self):
        self.is_running = False


def run_bot_with_watchdog():
    """
    Chạy bot với watchdog theo dõi.
    Tự động restart nếu bot crash hoặc bị treo.
    KHÔNG restart nếu bot dừng có chủ đích (equity stop, user stop).
    """
    restart_count = 0
    last_restart_time = None
    watchdog = BotWatchdog(timeout=WATCHDOG_TIMEOUT)
    should_restart = True  # Flag to control restart behavior
    
    while restart_count < MAX_RESTART_ATTEMPTS and should_restart:
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"\n{'='*60}")
            print(f"[{timestamp}] KHỞI ĐỘNG BOT (Lần {restart_count + 1})")
            print(f"{'='*60}\n")
            
            set_console_title(f"GoldTrader2 - Running (Restart #{restart_count})")
            
            # Chạy bot như subprocess
            cmd = [sys.executable, "main.py", "--mode", "live"]
            
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=1,
                universal_newlines=True,
                cwd=os.path.dirname(os.path.abspath(__file__))
            )
            
            watchdog.process = process
            watchdog.last_activity = time.time()
            last_cleanup = time.time()
            
            # Đọc output và kiểm tra watchdog
            while True:
                # Non-blocking read với timeout
                try:
                    # Đọc dòng từ stdout
                    line = process.stdout.readline()
                    
                    if line:
                        # Có output -> bot đang chạy
                        watchdog.update_activity()
                        print(line, end='', flush=True)
                        
                    # Kiểm tra process còn chạy không
                    poll_result = process.poll()
                    if poll_result is not None:
                        exit_code = poll_result
                        exit_code_name = {
                            EXIT_CODE_SUCCESS: "SUCCESS",
                            EXIT_CODE_ERROR: "ERROR",
                            EXIT_CODE_EQUITY_STOP: "EQUITY_STOP",
                            EXIT_CODE_USER_STOP: "USER_STOP",
                            EXIT_CODE_INTENTIONAL: "INTENTIONAL",
                            EXIT_CODE_MT5_CONNECTION: "MT5_CONNECTION",
                            EXIT_CODE_CRASH: "CRASH"
                        }.get(exit_code, f"UNKNOWN({exit_code})")
                        
                        print(f"\n[INFO] Bot đã dừng với exit code: {exit_code} ({exit_code_name})")
                        
                        # Check if this is an intentional stop - should NOT restart
                        if exit_code in NO_RESTART_EXIT_CODES:
                            print(f"[INFO] Exit code {exit_code_name} - KHÔNG tự động restart")
                            print("[INFO] Bot đã dừng có chủ đích. Vui lòng khởi động lại thủ công nếu cần.")
                            should_restart = False
                        else:
                            print(f"[INFO] Exit code {exit_code_name} - Sẽ tự động restart")
                            should_restart = True
                        break
                        
                    # Kiểm tra watchdog
                    if watchdog.is_hung():
                        print(f"\n[WARN] Phát hiện bot bị treo ({WATCHDOG_TIMEOUT}s không có output)")
                        print("[ACTION] Đang terminate và restart...")
                        should_restart = True  # Watchdog timeout = restart
                        try:
                            process.terminate()
                            process.wait(timeout=10)
                        except:
                            process.kill()
                        break
                        
                    # Memory cleanup định kỳ
                    if time.time() - last_cleanup > MEMORY_CLEANUP_INTERVAL:
                        memory_cleanup()
                        last_cleanup = time.time()
                        
                except Exception as e:
                    if "I/O operation" in str(e):
                        continue
                    raise
                    
        except KeyboardInterrupt:
            print("\n[INFO] Nhận Ctrl+C - Đang dừng bot...")
            if watchdog.process:
                watchdog.process.terminate()
            should_restart = False  # User stop = no restart
            break
            
        except Exception as e:
            print(f"\n[ERROR] Lỗi không mong đợi: {e}")
            should_restart = True  # Unexpected error = restart
            
        # Check if we should restart based on exit code
        if not should_restart:
            print("\n[INFO] Bot dừng có chủ đích - KHÔNG restart")
            break
            
        # Cooldown trước khi restart
        if ENABLE_AUTO_RESTART and restart_count < MAX_RESTART_ATTEMPTS - 1:
            print(f"\n[INFO] Chờ {RESTART_COOLDOWN}s trước khi restart...")
            set_console_title(f"GoldTrader2 - Restarting in {RESTART_COOLDOWN}s...")
            
            for i in range(RESTART_COOLDOWN, 0, -1):
                print(f"\r[INFO] Restart trong {i}s... (Nhấn Ctrl+C để dừng hẳn)", end='')
                time.sleep(1)
            print()
            
            restart_count += 1
            memory_cleanup()
        else:
            break
            
    if restart_count >= MAX_RESTART_ATTEMPTS:
        print(f"\n[ERROR] Đã vượt quá {MAX_RESTART_ATTEMPTS} lần restart. Dừng hẳn.")
        print("[TIP] Vui lòng kiểm tra lỗi và khởi động lại thủ công.")
        
    set_console_title("GoldTrader2 - Stopped")


def run_bot_simple():
    """
    Chạy bot trực tiếp (không có watchdog).
    Đơn giản hơn nhưng vẫn có Quick Edit fix.
    """
    print("\n[INFO] Chạy bot ở chế độ đơn giản (không có watchdog)...")
    print("[INFO] Nhấn Ctrl+C để dừng\n")
    
    set_console_title("GoldTrader2 - Live Mode")
    
    # Import và chạy trực tiếp
    import main
    main.main()


def main_wrapper():
    """Entry point chính"""
    print("="*60)
    print("  GOLDTRADER2 - WRAPPER AN TOÀN CHO WINDOWS")
    print("="*60)
    print()
    
    # Fix Quick Edit Mode
    if ENABLE_QUICK_EDIT_FIX:
        disable_quick_edit()
    
    print()
    print("[INFO] Chạy với Watchdog + Auto-restart")
    print("[INFO] Nhấn Ctrl+C để dừng bot")
    print()
    
    # Chạy thẳng watchdog mode (không hỏi confirm)
    run_bot_with_watchdog()


if __name__ == "__main__":
    main_wrapper()
