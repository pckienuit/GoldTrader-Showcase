"""
Cloud Reporter for GoldTrader2 Bot
Real-time monitoring via Supabase

Features:
- Singleton pattern for single instance across modules
- Async background thread for non-blocking sync
- Sync bot status, positions, trades, and alerts to Supabase
- Retry logic for failed operations
- Auto-disable after consecutive errors
- Pending queue for offline data
- Thread-safe operations
"""

import os
import json
import logging
import time
import threading
from queue import Queue, Empty
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from collections import deque

logger = logging.getLogger('GoldGridBot')

# Singleton instance
_cloud_reporter_instance = None


@dataclass
class BotStatusPayload:
    """Bot status data structure"""
    bot_id: str
    status: str  # 'running', 'paused', 'stopped', 'error'
    balance: float
    equity: float
    profit: float
    open_positions_count: int
    daily_trades: int
    daily_profit: float
    regime: str
    trend_direction: str
    current_session: str
    last_price: float
    iteration: int
    error_message: Optional[str] = None
    last_heartbeat: Optional[datetime] = None
    # Decision metrics (optional)
    ml_params: Optional[Dict[str, Any]] = None
    adaptive_params: Optional[Dict[str, Any]] = None
    filters: Optional[Dict[str, Any]] = None


def get_cloud_reporter():
    """Get singleton CloudReporter instance"""
    global _cloud_reporter_instance
    if _cloud_reporter_instance is None:
        _cloud_reporter_instance = CloudReporter()
    return _cloud_reporter_instance


class CloudReporter:
    """
    Manages real-time reporting to Supabase cloud database
    
    Features:
    - Non-blocking async sync via background thread
    - Thread-safe queue for operations
    - Automatic retry for failed operations
    - Graceful shutdown
    
    Usage:
        cloud = get_cloud_reporter()
        cloud.start()  # Start background worker
        
        if cloud.enabled:
            cloud.sync_status(BotStatusPayload(...))  # Non-blocking
            cloud.sync_positions([...])               # Non-blocking
            cloud.log_trade(trade_data)               # Non-blocking
            cloud.send_alert(level='WARNING', message='...')
        
        # On shutdown:
        cloud.stop()  # Wait for queue to flush
    """
    
    def __init__(self):
        """Initialize CloudReporter with Supabase connection"""
        self.enabled = False
        self.client = None
        self.bot_id = None
        
        # Threading components
        self.sync_queue = Queue(maxsize=1000)  # Thread-safe queue
        self.worker_thread = None
        self.stop_event = threading.Event()
        self.running = False
        
        # Error tracking
        self.consecutive_errors = 0
        self.max_consecutive_errors = 5
        self.last_error_time = None
        
        # Pending operations queue (for retry)
        self.pending_queue = deque(maxlen=100)  # Store last 100 failed operations
        
        # Rate limiting
        self.last_sync_time = 0
        self.min_sync_interval = 1.0  # Minimum 1 second between syncs
        
        # Statistics
        self.total_syncs = 0
        self.total_errors = 0
        self.last_success_time = None
        self.queue_size = 0  # Track queue size
        
        # Initialize connection
        self._initialize()
    
    def _initialize(self):
        """Initialize Supabase connection from environment variables"""
        try:
            # Import here to avoid dependency if not used
            from supabase import create_client, Client
            from dotenv import load_dotenv
            
            # Load environment variables from .env file
            load_dotenv()
            
            # Get credentials from environment
            supabase_url = os.getenv('SUPABASE_URL')
            supabase_key = os.getenv('SUPABASE_ANON_KEY')
            self.bot_id = os.getenv('BOT_ID', 'gold_trader_01')
            
            # Check if cloud reporting is enabled in config
            try:
                import config
                if not getattr(config, 'CLOUD_REPORTING_ENABLED', False):
                    logger.info("Cloud reporting disabled in config")
                    return
            except ImportError:
                pass
            
            if not supabase_url or not supabase_key:
                logger.warning(
                    "Supabase credentials not found in environment. "
                    "Set SUPABASE_URL and SUPABASE_ANON_KEY in .env file to enable cloud reporting."
                )
                return
            
            # Create Supabase client
            self.client = create_client(supabase_url, supabase_key)
            self.enabled = True
            self.last_success_time = datetime.now()
            
            logger.info(f"CloudReporter initialized successfully. Bot ID: {self.bot_id}")
            logger.info("Call cloud.start() to begin background sync worker")
            
        except ImportError as e:
            logger.warning(f"Supabase library not installed: {e}. Install with: pip install supabase")
        except Exception as e:
            logger.warning(f"Failed to initialize CloudReporter: {e}")
    
    def start(self):
        """Start background worker thread for async syncing"""
        if not self.enabled:
            logger.debug("CloudReporter not enabled, skipping worker start")
            return
        
        if self.running:
            logger.debug("CloudReporter worker already running")
            return
        
        self.running = True
        self.stop_event.clear()
        self.worker_thread = threading.Thread(
            target=self._worker_loop,
            name="CloudReporter-Worker",
            daemon=True  # Daemon thread will auto-close on program exit
        )
        self.worker_thread.start()
        logger.info("CloudReporter background worker started (non-blocking sync)")
    
    def stop(self, timeout: float = 10.0):
        """
        Stop background worker and wait for queue to flush
        
        Args:
            timeout: Maximum seconds to wait for queue flush
        """
        if not self.running:
            return
        
        logger.info("Stopping CloudReporter worker...")
        self.stop_event.set()
        
        # Wait for worker thread to finish (with timeout)
        if self.worker_thread and self.worker_thread.is_alive():
            self.worker_thread.join(timeout=timeout)
            if self.worker_thread.is_alive():
                logger.warning("CloudReporter worker did not stop in time, forcing shutdown")
            else:
                logger.info("CloudReporter worker stopped cleanly")
        
        self.running = False
    
    def _worker_loop(self):
        """Background worker loop - processes sync operations from queue"""
        logger.debug("CloudReporter worker loop started")
        
        while not self.stop_event.is_set():
            try:
                # Get operation from queue (blocking with timeout)
                try:
                    operation = self.sync_queue.get(timeout=1.0)
                except Empty:
                    continue  # Timeout, check stop_event and continue
                
                # Update queue size stat
                self.queue_size = self.sync_queue.qsize()
                
                # Process operation based on type
                op_type = operation.get('type')
                data = operation.get('data')
                
                if op_type == 'status':
                    self._sync_status_sync(data)
                elif op_type == 'positions':
                    self._sync_positions_sync(data)
                elif op_type == 'trade':
                    self._log_trade_sync(data)
                elif op_type == 'alert':
                    self._send_alert_sync(data)
                elif op_type == 'daily_summary':
                    self._sync_daily_summary_sync(data)
                else:
                    logger.warning(f"Unknown operation type: {op_type}")
                
                # Mark task as done
                self.sync_queue.task_done()
                
            except Exception as e:
                logger.error(f"CloudReporter worker error: {e}", exc_info=True)
                time.sleep(1)  # Brief pause on error
        
        # Flush remaining items before exit
        logger.info(f"CloudReporter worker flushing {self.sync_queue.qsize()} remaining items...")
        while not self.sync_queue.empty():
            try:
                operation = self.sync_queue.get_nowait()
                op_type = operation.get('type')
                data = operation.get('data')
                
                if op_type == 'status':
                    self._sync_status_sync(data)
                elif op_type == 'positions':
                    self._sync_positions_sync(data)
                elif op_type == 'trade':
                    self._log_trade_sync(data)
                
                self.sync_queue.task_done()
            except Empty:
                break
            except Exception as e:
                logger.error(f"Error flushing operation: {e}")
        
        logger.debug("CloudReporter worker loop exited")
    
    def _enqueue_operation(self, op_type: str, data: Any) -> bool:
        """
        Enqueue operation for background processing (non-blocking)
        
        Returns:
            True if enqueued successfully, False if queue full or disabled
        """
        if not self.enabled or not self.running:
            return False
        
        try:
            # Non-blocking put with immediate failure if full
            self.sync_queue.put_nowait({
                'type': op_type,
                'data': data,
                'timestamp': time.time()
            })
            return True
        except Exception as e:
            logger.debug(f"Failed to enqueue {op_type}: {e}")
            return False
    
    def _should_disable(self) -> bool:
        """Check if reporter should auto-disable due to errors"""
        if self.consecutive_errors >= self.max_consecutive_errors:
            if self.last_error_time:
                # Auto re-enable after 5 minutes
                time_since_error = time.time() - self.last_error_time
                if time_since_error > 300:  # 5 minutes
                    logger.info("CloudReporter: Attempting to re-enable after cooldown period")
                    self.consecutive_errors = 0
                    return False
                return True
            return True
        return False
    
    def _handle_error(self, operation: str, error: Exception, data: Optional[Dict] = None):
        """Handle sync errors with retry logic"""
        self.consecutive_errors += 1
        self.total_errors += 1
        self.last_error_time = time.time()
        
        logger.debug(f"CloudReporter error in {operation}: {error} (consecutive: {self.consecutive_errors})")
        
        # Add to pending queue for retry (except for status syncs - too frequent)
        if data and operation not in ['sync_status']:
            self.pending_queue.append({
                'operation': operation,
                'data': data,
                'timestamp': datetime.now().isoformat(),
                'retry_count': 0
            })
        
        # Auto-disable if too many errors
        if self._should_disable():
            logger.error(
                f"CloudReporter auto-disabled after {self.consecutive_errors} consecutive errors. "
                f"Will retry in 5 minutes."
            )
            self.enabled = False
    
    def _handle_success(self, operation: str):
        """Handle successful sync"""
        self.consecutive_errors = 0
        self.last_success_time = datetime.now()
        self.total_syncs += 1
        
        # Re-enable if was disabled
        if not self.enabled and self.client:
            logger.info("CloudReporter re-enabled after successful sync")
            self.enabled = True
    
    def _rate_limit_check(self) -> bool:
        """Check if we should skip this sync due to rate limiting"""
        now = time.time()
        if now - self.last_sync_time < self.min_sync_interval:
            return False
        self.last_sync_time = now
        return True
    
    def sync_status(self, status: BotStatusPayload) -> bool:
        """
        Sync bot status to Supabase (non-blocking, enqueued)
        
        Args:
            status: BotStatusPayload with current bot state
            
        Returns:
            True if enqueued successfully, False otherwise
        """
        return self._enqueue_operation('status', status)
    
    @staticmethod
    def _sanitize_dict(d: dict) -> dict:
        """Convert all values in dict to JSON-serializable Python native types.
        Handles numpy int/float, bool, lists, nested dicts, and datetime."""
        import numbers
        clean = {}
        for k, v in d.items():
            if v is None:
                clean[k] = None
            elif isinstance(v, bool):
                clean[k] = v
            elif isinstance(v, numbers.Integral):
                clean[k] = int(v)
            elif isinstance(v, numbers.Real):
                clean[k] = float(v)
            elif isinstance(v, str):
                clean[k] = v
            elif isinstance(v, dict):
                clean[k] = CloudReporter._sanitize_dict(v)
            elif isinstance(v, (list, tuple)):
                clean[k] = [
                    int(x) if isinstance(x, numbers.Integral) else
                    float(x) if isinstance(x, numbers.Real) else
                    str(x) if not isinstance(x, (str, bool, type(None))) else x
                    for x in v
                ]
            else:
                clean[k] = str(v)
        return clean

    def _sync_status_sync(self, status: BotStatusPayload) -> bool:
        """
        Sync bot status to Supabase synchronously (called from worker thread)
        
        Args:
            status: BotStatusPayload with current bot state
            
        Returns:
            True if successful, False otherwise
        """
        if not self.enabled or not self.client:
            return False
        
        if self._should_disable():
            return False
        
        try:
            # Add timestamp and bot_id
            status.bot_id = self.bot_id
            status.last_heartbeat = datetime.now(timezone.utc)
            
            # Convert to dict
            data = asdict(status)
            
            # Convert datetime to ISO string
            if data['last_heartbeat']:
                data['last_heartbeat'] = data['last_heartbeat'].isoformat()
            
            # Sanitize JSONB fields: convert numpy/non-serializable values to native Python types
            for jsonb_field in ('ml_params', 'adaptive_params', 'filters'):
                val = data.get(jsonb_field)
                if val is None:
                    data[jsonb_field] = {}
                elif isinstance(val, dict):
                    data[jsonb_field] = self._sanitize_dict(val)
            
            # Upsert to bot_status table
            result = self.client.table('bot_status').upsert(
                data,
                on_conflict='bot_id'
            ).execute()
            
            self._handle_success('sync_status')
            logger.debug(f"✓ Synced bot status (status={status.status}, balance=${status.balance:.2f})")
            return True
            
        except Exception as e:
            self._handle_error('sync_status', e)
            return False
    
    def sync_positions(self, positions: List[Dict]) -> bool:
        """
        Sync open positions to Supabase (non-blocking, enqueued)
        
        Args:
            positions: List of position dicts from MT5
            
        Returns:
            True if enqueued successfully, False otherwise
        """
        return self._enqueue_operation('positions', positions)
    
    def _calculate_profit_pips(self, pos: Dict) -> float:
        """Calculate profit in pips from position data
        
        Args:
            pos: Position dict from MT5
            
        Returns:
            Profit in pips (rounded to 1 decimal)
        """
        profit_pips = pos.get('profit_pips')
        if profit_pips is not None and profit_pips != 0.0:
            return round(float(profit_pips), 1)
        
        # Fallback: calculate from price difference
        # MT5 uses price_open / price_current
        entry = pos.get('price_open', pos.get('price', 0))
        current = pos.get('price_current', pos.get('current_price', entry))
        
        if entry > 0 and current > 0:
            order_type = pos.get('type', 0)
            if order_type == 0 or str(order_type).upper() == 'BUY':  # BUY
                return round((current - entry) * 100, 1)
            else:  # SELL
                return round((entry - current) * 100, 1)
        
        return 0.0
    
    def _sync_positions_sync(self, positions: List[Dict]) -> bool:
        """
        Sync open positions to Supabase synchronously (called from worker thread)
        
        Args:
            positions: List of position dicts from MT5
            
        Returns:
            True if successful, False otherwise
        """
        if not self.enabled or not self.client:
            return False
        
        if self._should_disable():
            return False
        
        try:
            # Delete all existing positions for this bot
            self.client.table('open_positions').delete().eq('bot_id', self.bot_id).execute()
            
            # Insert new positions if any
            if positions:
                positions_data = []
                for pos in positions:
                    positions_data.append({
                        'bot_id': self.bot_id,
                        'ticket': pos.get('ticket'),
                        'symbol': pos.get('symbol'),
                        'type': pos.get('type_name', 'BUY' if pos.get('type', 0) == 0 else 'SELL'),
                        'volume': pos.get('volume'),
                        'entry_price': pos.get('price_open', pos.get('price')),
                        'current_price': pos.get('price_current', pos.get('current_price', pos.get('price_open'))),
                        'sl': pos.get('sl'),
                        'tp': pos.get('tp'),
                        'profit': pos.get('profit', 0.0),
                        'profit_pips': self._calculate_profit_pips(pos),
                        'comment': pos.get('comment', ''),
                        'open_time': (
                            datetime.fromtimestamp(pos['time'], tz=timezone.utc).isoformat()
                            if isinstance(pos.get('time'), (int, float))
                            else (pos['time'].isoformat() if hasattr(pos.get('time'), 'isoformat')
                                  else datetime.now(timezone.utc).isoformat())
                        ),
                        'last_update': datetime.now(timezone.utc).isoformat()
                    })
                
                self.client.table('open_positions').insert(positions_data).execute()
            
            self._handle_success('sync_positions')
            logger.debug(f"✓ Synced {len(positions)} positions")
            return True
            
        except Exception as e:
            self._handle_error('sync_positions', e, {'positions': positions})
            return False
    
    def log_trade(self, trade_data: Dict) -> bool:
        """
        Log closed trade to Supabase (non-blocking, enqueued)
        
        Args:
            trade_data: Trade info dict from trade_history_logger
            
        Returns:
            True if enqueued successfully, False otherwise
        """
        return self._enqueue_operation('trade', trade_data)
    
    def _log_trade_sync(self, trade_data: Dict) -> bool:
        """
        Log closed trade to Supabase synchronously (called from worker thread)
        
        Args:
            trade_data: Trade info dict from trade_history_logger
            
        Returns:
            True if successful, False otherwise
        """
        if not self.enabled or not self.client:
            return False
        
        if self._should_disable():
            return False
        
        try:
            # Prepare trade data for Supabase
            supabase_trade = {
                'bot_id': self.bot_id,
                'ticket': trade_data.get('ticket'),
                'symbol': trade_data.get('symbol'),
                'type': trade_data.get('type'),
                'volume': trade_data.get('volume'),
                'entry_price': trade_data.get('entry_price'),
                'exit_price': trade_data.get('exit_price'),
                'sl': trade_data.get('sl'),
                'tp': trade_data.get('tp'),
                'profit_usd': trade_data.get('profit_usd', 0.0),
                'profit_pips': trade_data.get('profit_pips', 0.0),
                'outcome': trade_data.get('outcome', 'UNKNOWN'),
                'trade_type': trade_data.get('trade_type', 'OTHER'),
                'regime': trade_data.get('regime', 'NOT_TRACKED'),
                'session': trade_data.get('session', 'NOT_TRACKED'),
                'comment': trade_data.get('comment', ''),
                'magic': trade_data.get('magic'),
                'open_time': trade_data.get('open_time', datetime.now(timezone.utc)).isoformat(),
                'close_time': trade_data.get('close_time', datetime.now(timezone.utc)).isoformat(),
                'hold_time_minutes': trade_data.get('hold_time_minutes', 0.0),
                'logged_at': datetime.now(timezone.utc).isoformat()
            }
            
            # Upsert to trade_history table (on conflict: bot_id + ticket)
            result = self.client.table('trade_history').upsert(
                supabase_trade,
                on_conflict='bot_id,ticket'
            ).execute()
            
            self._handle_success('log_trade')
            logger.debug(f"Trade #{trade_data.get('ticket')} synced to cloud")
            return True
            
        except Exception as e:
            self._handle_error('log_trade', e, trade_data)
            return False
    
    def send_alert(
        self, 
        level: str, 
        message: str, 
        category: str = 'GENERAL',
        metadata: Optional[Dict] = None
    ) -> bool:
        """
        Send alert to Supabase (non-blocking, enqueued)
        
        Args:
            level: Alert level ('INFO', 'WARNING', 'ERROR', 'CRITICAL')
            message: Alert message
            category: Alert category ('GENERAL', 'TRADE', 'RISK', 'SYSTEM', 'ML')
            metadata: Optional additional data
            
        Returns:
            True if enqueued successfully, False otherwise
        """
        alert_data = {
            'level': level,
            'message': message,
            'category': category,
            'metadata': metadata
        }
        return self._enqueue_operation('alert', alert_data)
    
    def _send_alert_sync(self, alert_data: Dict) -> bool:
        """
        Send alert to Supabase synchronously (called from worker thread)
        
        Args:
            alert_data: Alert data dict
            
        Returns:
            True if successful, False otherwise
        """
        if not self.enabled or not self.client:
            return False
        
        if self._should_disable():
            return False
        
        try:
            supabase_alert = {
                'bot_id': self.bot_id,
                'level': alert_data['level'].upper(),
                'category': alert_data['category'].upper(),
                'message': alert_data['message'],
                'metadata': json.dumps(alert_data.get('metadata')) if alert_data.get('metadata') else None,
                'created_at': datetime.now(timezone.utc).isoformat(),
                'is_read': False
            }
            
            result = self.client.table('alerts').insert(supabase_alert).execute()
            
            self._handle_success('send_alert')
            logger.debug(f"✓ Alert sent: [{alert_data['level']}] {alert_data['message'][:50]}")
            return True
            
        except Exception as e:
            self._handle_error('send_alert', e, alert_data)
            return False
    
    def sync_daily_summary(self, summary_data: Dict) -> bool:
        """
        Sync daily summary statistics to Supabase (non-blocking, enqueued)
        
        Args:
            summary_data: Daily summary dict with trades count, profit, etc.
            
        Returns:
            True if enqueued successfully, False otherwise
        """
        return self._enqueue_operation('daily_summary', summary_data)
    
    def _sync_daily_summary_sync(self, summary_data: Dict) -> bool:
        """
        Sync daily summary statistics to Supabase synchronously (called from worker thread)
        
        Args:
            summary_data: Daily summary dict with trades count, profit, etc.
            
        Returns:
            True if successful, False otherwise
        """
        if not self.enabled or not self.client:
            return False
        
        if self._should_disable():
            return False
        
        try:
            today = datetime.now().date().isoformat()
            
            supabase_summary = {
                'bot_id': self.bot_id,
                'date': today,
                'total_trades': summary_data.get('total_trades', 0),
                'wins': summary_data.get('wins', 0),
                'losses': summary_data.get('losses', 0),
                'breakeven': summary_data.get('breakeven', 0),
                'total_profit_usd': summary_data.get('total_profit_usd', 0.0),
                'total_profit_pips': summary_data.get('total_profit_pips', 0.0),
                'win_rate': summary_data.get('win_rate', 0.0),
                'avg_win_usd': summary_data.get('avg_win_usd', 0.0),
                'avg_loss_usd': summary_data.get('avg_loss_usd', 0.0),
                'max_win_usd': summary_data.get('max_win_usd', 0.0),
                'max_loss_usd': summary_data.get('max_loss_usd', 0.0),
                'updated_at': datetime.now(timezone.utc).isoformat()
            }
            
            result = self.client.table('daily_summary').upsert(
                supabase_summary,
                on_conflict='bot_id,date'
            ).execute()
            
            self._handle_success('sync_daily_summary')
            logger.debug(f"✓ Daily summary synced ({summary_data.get('total_trades', 0)} trades)")
            return True
            
        except Exception as e:
            self._handle_error('sync_daily_summary', e, summary_data)
            return False
    
    def retry_pending_operations(self, max_retries: int = 3):
        """
        Retry pending operations from queue
        
        Args:
            max_retries: Maximum retry attempts per operation
        """
        if not self.enabled or not self.client or not self.pending_queue:
            return
        
        retry_count = 0
        max_batch_size = 10  # Process max 10 pending operations per call
        
        while self.pending_queue and retry_count < max_batch_size:
            try:
                operation = self.pending_queue.popleft()
                
                # Check retry count
                if operation['retry_count'] >= max_retries:
                    logger.debug(f"Dropping operation after {max_retries} retries: {operation['operation']}")
                    continue
                
                operation['retry_count'] += 1
                
                # Retry based on operation type
                op_type = operation['operation']
                data = operation['data']
                
                if op_type == 'log_trade':
                    success = self.log_trade(data)
                elif op_type == 'send_alert':
                    success = self.send_alert(
                        data.get('level', 'INFO'),
                        data.get('message', ''),
                        data.get('category', 'GENERAL'),
                        data.get('metadata')
                    )
                elif op_type == 'sync_daily_summary':
                    success = self.sync_daily_summary(data)
                else:
                    continue
                
                # Re-queue if failed
                if not success:
                    self.pending_queue.append(operation)
                else:
                    logger.debug(f"Successfully retried: {op_type}")
                
                retry_count += 1
                
            except Exception as e:
                logger.debug(f"Error retrying operation: {e}")
                continue
    
    def get_stats(self) -> Dict[str, Any]:
        """Get CloudReporter statistics"""
        return {
            'enabled': self.enabled,
            'running': self.running,
            'bot_id': self.bot_id,
            'total_syncs': self.total_syncs,
            'total_errors': self.total_errors,
            'consecutive_errors': self.consecutive_errors,
            'pending_operations': len(self.pending_queue),
            'queue_size': self.queue_size if hasattr(self, 'queue_size') else 0,
            'last_success_time': self.last_success_time.isoformat() if self.last_success_time else None,
            'last_error_time': datetime.fromtimestamp(self.last_error_time).isoformat() if self.last_error_time else None
        }
