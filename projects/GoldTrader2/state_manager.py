"""
Adaptive M1 Gold Grid Bot - State Manager
Persistent state management to survive bot restarts

Features:
1. Save all critical state to disk automatically
2. Load state on restart (resume exactly where left off)
3. State validation and cleanup
4. Atomic writes (prevents corruption on crash)
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Set
import config
import utils

logger = utils.setup_logging()


class StateManager:
    """
    Manages persistent state for the bot
    
    State includes:
    - Regime tracking (previous_regime, previous_trend_direction)
    - Trend Following tickets
    - Grid update timestamps
    - Consecutive loss counters
    - Position tracking
    - Prediction history
    """
    
    STATE_FILE = "logs/bot_state.json"
    BACKUP_STATE_FILE = "logs/bot_state.json.bak"
    
    def __init__(self):
        """Initialize State Manager and load existing state"""
        self.logger = logger
        self.state = self._get_default_state()
        
        # Ensure directory exists
        utils.ensure_directory_exists(self.STATE_FILE)
        
        # Load existing state if available
        self._load_state()
        
        self.logger.info(f"State Manager initialized. State file: {self.STATE_FILE}")
    
    def _get_default_state(self) -> Dict[str, Any]:
        """Get default state structure"""
        return {
            # Version for future migrations
            'version': '1.0',
            'last_save_time': None,
            
            # Regime tracking
            'previous_regime': 'SIDEWAYS',
            'previous_trend_direction': 'NEUTRAL',
            'current_regime': 'SIDEWAYS',
            'current_trend_direction': 'NEUTRAL',
            
            # Trend Following tickets (list of ticket numbers)
            'trend_follow_tickets': [],
            
            # Timestamps (ISO format strings)
            'last_grid_update': None,
            'last_retrain_check': None,
            'last_prediction_timestamp': None,
            
            # Prediction tracking
            'last_predicted_atr': 0.0,
            'last_predicted_regime': 'SIDEWAYS',
            
            # Consecutive loss tracking
            'tf_consecutive_losses': 0,
            'tf_pause_until': None,
            'mild_trend_consecutive_losses': 0,
            'mild_trend_pause_until': None,
            
            # Position tracking (for detecting closed positions on restart)
            'last_known_position_tickets': [],
            
            # Iteration counter (for debugging)
            'iteration': 0,
            
            # Drift pause tracking (for Model Drift Kill Switch)
            'drift_pause_until': None,
            
            # ML params cache
            'ml_params_cache': {
                'regime': 'SIDEWAYS',
                'predicted_atr': 0,
                'grid_step_pips': config.BASE_GRID_STEP_PIPS,
                'tp_pips': config.BASE_TP_PIPS,
                'should_pause': False,
                'use_trend_following': False,
                'counter_trend_allowed': True,
                'max_positions': 2
            }
        }
    
    # ========================================
    # STATE PERSISTENCE
    # ========================================
    
    def _load_state(self) -> bool:
        """
        Load state from disk
        
        Tries main file first, then backup
        Returns True if state loaded successfully
        """
        # Try main state file first
        if os.path.exists(self.STATE_FILE):
            try:
                with open(self.STATE_FILE, 'r', encoding='utf-8') as f:
                    loaded_state = json.load(f)
                
                # Merge with default (for new fields added in updates)
                self.state = self._merge_state(loaded_state)
                
                self.logger.info(f"State loaded from {self.STATE_FILE}")
                self._log_state_summary()
                return True
                
            except (json.JSONDecodeError, IOError) as e:
                self.logger.warning(f"Failed to load state from {self.STATE_FILE}: {e}")
        
        # Try backup file
        if os.path.exists(self.BACKUP_STATE_FILE):
            try:
                with open(self.BACKUP_STATE_FILE, 'r', encoding='utf-8') as f:
                    loaded_state = json.load(f)
                
                self.state = self._merge_state(loaded_state)
                
                self.logger.warning(f"State loaded from BACKUP file {self.BACKUP_STATE_FILE}")
                self._log_state_summary()
                return True
                
            except (json.JSONDecodeError, IOError) as e:
                self.logger.warning(f"Failed to load backup state: {e}")
        
        self.logger.info("No existing state found, using defaults")
        return False
    
    def _merge_state(self, loaded_state: Dict) -> Dict:
        """
        Merge loaded state with default state
        
        This ensures new fields are added when bot is updated
        """
        default = self._get_default_state()
        
        # Deep merge
        for key, default_value in default.items():
            if key not in loaded_state:
                loaded_state[key] = default_value
            elif isinstance(default_value, dict) and isinstance(loaded_state.get(key), dict):
                # Merge nested dicts
                for sub_key, sub_default in default_value.items():
                    if sub_key not in loaded_state[key]:
                        loaded_state[key][sub_key] = sub_default
        
        return loaded_state
    
    def save_state(self) -> bool:
        """
        Save state to disk atomically
        
        Process:
        1. Write to temp file
        2. Copy current state to backup
        3. Rename temp to main
        
        Returns True if successful
        """
        self.state['last_save_time'] = datetime.now().isoformat()
        
        temp_file = self.STATE_FILE + '.tmp'
        
        try:
            # Write to temp file
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(self.state, f, indent=2, ensure_ascii=False)
            
            # Backup current state (if exists)
            if os.path.exists(self.STATE_FILE):
                try:
                    os.replace(self.STATE_FILE, self.BACKUP_STATE_FILE)
                except OSError:
                    pass  # Non-critical, continue
            
            # Rename temp to main
            os.replace(temp_file, self.STATE_FILE)
            
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to save state: {e}")
            # Cleanup temp file if exists
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except OSError:
                    pass
            return False
    
    def _log_state_summary(self):
        """Log a summary of loaded state"""
        self.logger.info("=" * 50)
        self.logger.info("RESTORED BOT STATE:")
        self.logger.info(f"  Previous regime: {self.state.get('previous_regime', 'N/A')}")
        self.logger.info(f"  Previous trend: {self.state.get('previous_trend_direction', 'N/A')}")
        self.logger.info(f"  TF tickets: {len(self.state.get('trend_follow_tickets', []))}")
        self.logger.info(f"  Iteration: {self.state.get('iteration', 0)}")
        
        # Parse timestamps
        last_grid = self.state.get('last_grid_update')
        last_retrain = self.state.get('last_retrain_check')
        
        if last_grid:
            try:
                last_grid_dt = datetime.fromisoformat(last_grid)
                mins_ago = (datetime.now() - last_grid_dt).total_seconds() / 60
                self.logger.info(f"  Last grid update: {mins_ago:.0f} mins ago")
            except:
                pass
        
        if last_retrain:
            try:
                last_retrain_dt = datetime.fromisoformat(last_retrain)
                hours_ago = (datetime.now() - last_retrain_dt).total_seconds() / 3600
                self.logger.info(f"  Last retrain check: {hours_ago:.1f} hours ago")
            except:
                pass
        
        last_save = self.state.get('last_save_time')
        if last_save:
            try:
                last_save_dt = datetime.fromisoformat(last_save)
                mins_ago = (datetime.now() - last_save_dt).total_seconds() / 60
                self.logger.info(f"  State saved: {mins_ago:.0f} mins ago")
            except:
                pass
        
        self.logger.info("=" * 50)
    
    # ========================================
    # STATE GETTERS/SETTERS
    # ========================================
    
    # --- Regime ---
    
    def get_previous_regime(self) -> str:
        return self.state.get('previous_regime', 'SIDEWAYS')
    
    def set_previous_regime(self, regime: str):
        self.state['previous_regime'] = regime
    
    def get_previous_trend_direction(self) -> str:
        return self.state.get('previous_trend_direction', 'NEUTRAL')
    
    def set_previous_trend_direction(self, direction: str):
        self.state['previous_trend_direction'] = direction
    
    def get_current_regime(self) -> str:
        return self.state.get('current_regime', 'SIDEWAYS')
    
    def set_current_regime(self, regime: str):
        self.state['current_regime'] = regime
    
    def get_current_trend_direction(self) -> str:
        return self.state.get('current_trend_direction', 'NEUTRAL')
    
    def set_current_trend_direction(self, direction: str):
        self.state['current_trend_direction'] = direction
    
    # --- Trend Following Tickets ---
    
    def get_trend_follow_tickets(self) -> Set[int]:
        """Get set of TF ticket numbers"""
        tickets = self.state.get('trend_follow_tickets', [])
        return set(tickets)
    
    def set_trend_follow_tickets(self, tickets: Set[int]):
        """Set TF ticket numbers"""
        self.state['trend_follow_tickets'] = list(tickets)
    
    def add_trend_follow_ticket(self, ticket: int):
        """Add a TF ticket"""
        tickets = set(self.state.get('trend_follow_tickets', []))
        tickets.add(ticket)
        self.state['trend_follow_tickets'] = list(tickets)
    
    def remove_trend_follow_ticket(self, ticket: int):
        """Remove a TF ticket"""
        tickets = set(self.state.get('trend_follow_tickets', []))
        tickets.discard(ticket)
        self.state['trend_follow_tickets'] = list(tickets)
    
    # --- Timestamps ---
    
    def get_last_grid_update(self) -> Optional[datetime]:
        ts = self.state.get('last_grid_update')
        if ts:
            try:
                return datetime.fromisoformat(ts)
            except:
                pass
        return None
    
    def set_last_grid_update(self, dt: datetime):
        self.state['last_grid_update'] = dt.isoformat()
    
    def get_last_retrain_check(self) -> Optional[datetime]:
        ts = self.state.get('last_retrain_check')
        if ts:
            try:
                return datetime.fromisoformat(ts)
            except:
                pass
        return None
    
    def set_last_retrain_check(self, dt: datetime):
        self.state['last_retrain_check'] = dt.isoformat()
    
    def get_last_prediction_timestamp(self) -> Optional[datetime]:
        ts = self.state.get('last_prediction_timestamp')
        if ts:
            try:
                return datetime.fromisoformat(ts)
            except:
                pass
        return None
    
    def set_last_prediction_timestamp(self, dt: datetime):
        self.state['last_prediction_timestamp'] = dt.isoformat()
    
    # --- Prediction tracking ---
    
    def get_last_predicted_atr(self) -> float:
        return self.state.get('last_predicted_atr', 0.0)
    
    def set_last_predicted_atr(self, atr: float):
        self.state['last_predicted_atr'] = float(atr)
    
    def get_last_predicted_regime(self) -> str:
        return self.state.get('last_predicted_regime', 'SIDEWAYS')
    
    def set_last_predicted_regime(self, regime: str):
        self.state['last_predicted_regime'] = regime
    
    # --- Consecutive loss tracking ---
    
    def get_tf_consecutive_losses(self) -> int:
        return self.state.get('tf_consecutive_losses', 0)
    
    def increment_tf_consecutive_losses(self):
        self.state['tf_consecutive_losses'] = self.state.get('tf_consecutive_losses', 0) + 1
    
    def reset_tf_consecutive_losses(self):
        self.state['tf_consecutive_losses'] = 0
    
    def get_tf_pause_until(self) -> Optional[datetime]:
        ts = self.state.get('tf_pause_until')
        if ts:
            try:
                return datetime.fromisoformat(ts)
            except:
                pass
        return None
    
    def set_tf_pause_until(self, dt: datetime):
        self.state['tf_pause_until'] = dt.isoformat()
    
    def clear_tf_pause(self):
        self.state['tf_pause_until'] = None
    
    def is_tf_paused(self) -> bool:
        """Check if TF trading is paused due to consecutive losses"""
        pause_until = self.get_tf_pause_until()
        if pause_until and datetime.now() < pause_until:
            return True
        # Auto-clear pause if time passed
        if pause_until:
            self.clear_tf_pause()
        return False
    
    def get_mild_trend_consecutive_losses(self) -> int:
        return self.state.get('mild_trend_consecutive_losses', 0)
    
    def increment_mild_trend_consecutive_losses(self):
        self.state['mild_trend_consecutive_losses'] = self.state.get('mild_trend_consecutive_losses', 0) + 1
    
    def reset_mild_trend_consecutive_losses(self):
        self.state['mild_trend_consecutive_losses'] = 0
    
    # --- Drift pause tracking (Model Drift Kill Switch) ---
    
    def get_drift_pause_until(self) -> Optional[datetime]:
        """Get the drift pause end time"""
        ts = self.state.get('drift_pause_until')
        if ts:
            try:
                return datetime.fromisoformat(ts)
            except:
                pass
        return None
    
    def set_drift_pause_until(self, dt: datetime):
        """Set when drift pause should end"""
        self.state['drift_pause_until'] = dt.isoformat()
    
    def clear_drift_pause(self):
        """Clear drift pause"""
        self.state['drift_pause_until'] = None
    
    def is_drift_paused(self) -> bool:
        """Check if trading is paused due to model drift"""
        pause_until = self.get_drift_pause_until()
        if pause_until and datetime.now() < pause_until:
            return True
        # Auto-clear pause if time passed
        if pause_until:
            self.clear_drift_pause()
        return False
    
    # --- Position tracking ---
    
    def get_last_known_position_tickets(self) -> List[int]:
        return self.state.get('last_known_position_tickets', [])
    
    def set_last_known_position_tickets(self, tickets: List[int]):
        self.state['last_known_position_tickets'] = list(tickets)
    
    # --- Iteration counter ---
    
    def get_iteration(self) -> int:
        return self.state.get('iteration', 0)
    
    def set_iteration(self, iteration: int):
        self.state['iteration'] = iteration
    
    def increment_iteration(self) -> int:
        self.state['iteration'] = self.state.get('iteration', 0) + 1
        return self.state['iteration']
    
    # --- ML params cache ---
    
    def get_ml_params_cache(self) -> Dict:
        return self.state.get('ml_params_cache', {})
    
    def set_ml_params_cache(self, ml_params: Dict):
        """Cache ML params (only serializable fields)"""
        cache = {
            'regime': ml_params.get('regime', 'SIDEWAYS'),
            'predicted_atr': float(ml_params.get('predicted_atr', 0)),
            'grid_step_pips': float(ml_params.get('grid_step_pips', config.BASE_GRID_STEP_PIPS)),
            'tp_pips': float(ml_params.get('tp_pips', config.BASE_TP_PIPS)),
            'should_pause': bool(ml_params.get('should_pause', False)),
            'use_trend_following': bool(ml_params.get('use_trend_following', False)),
            'counter_trend_allowed': bool(ml_params.get('counter_trend_allowed', True)),
            'max_positions': int(ml_params.get('max_positions', 2)),
            'trend_direction': ml_params.get('trend_direction', 'NEUTRAL')
        }
        self.state['ml_params_cache'] = cache
    
    # ========================================
    # CLEANUP AND VALIDATION
    # ========================================
    
    def validate_tf_tickets(self, open_position_tickets: Set[int]) -> Set[int]:
        """
        Validate TF tickets against currently open positions
        
        Removes tickets that are no longer open (position was closed)
        
        open_position_tickets: set of currently open position ticket numbers
        Returns: validated TF tickets
        """
        current_tf_tickets = self.get_trend_follow_tickets()
        valid_tf_tickets = current_tf_tickets & open_position_tickets
        
        removed = current_tf_tickets - valid_tf_tickets
        if removed:
            self.logger.info(f"Cleaned up {len(removed)} stale TF tickets: {list(removed)}")
        
        self.set_trend_follow_tickets(valid_tf_tickets)
        return valid_tf_tickets
    
    def cleanup_old_state(self, max_age_hours: int = 24):
        """
        Clean up state data older than specified hours
        
        This prevents state file from growing too large
        """
        # Currently no cleanup needed for simple state
        # This function is for future expansion (e.g., prediction history)
        pass


# Singleton instance
_state_manager: Optional[StateManager] = None


def get_state_manager() -> StateManager:
    """Get or create StateManager singleton"""
    global _state_manager
    if _state_manager is None:
        _state_manager = StateManager()
    return _state_manager


# ========================================
# MAIN - Test State Manager
# ========================================
if __name__ == "__main__":
    print("Testing State Manager...")
    
    sm = get_state_manager()
    
    # Test setting values
    print("\n1. Setting test values...")
    sm.set_previous_regime('TRENDING')
    sm.set_previous_trend_direction('BULLISH')
    sm.add_trend_follow_ticket(12345)
    sm.add_trend_follow_ticket(67890)
    sm.set_last_grid_update(datetime.now())
    sm.set_iteration(100)
    
    # Save state
    print("\n2. Saving state...")
    sm.save_state()
    print(f"State saved to {sm.STATE_FILE}")
    
    # Create new instance to test loading
    print("\n3. Loading state...")
    sm2 = StateManager()
    
    print(f"\nLoaded values:")
    print(f"  Previous regime: {sm2.get_previous_regime()}")
    print(f"  Previous trend: {sm2.get_previous_trend_direction()}")
    print(f"  TF tickets: {sm2.get_trend_follow_tickets()}")
    print(f"  Iteration: {sm2.get_iteration()}")
    print(f"  Last grid update: {sm2.get_last_grid_update()}")
    
    print("\n✓ State Manager tested successfully")
