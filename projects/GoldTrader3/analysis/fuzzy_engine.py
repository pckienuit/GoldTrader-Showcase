import numpy as np
import skfuzzy as fuzz
from skfuzzy import control as ctrl
from loguru import logger

class FuzzyEngine:
    def __init__(self):
        self.system = self._build_engine()
        
    def _build_engine(self):
        """Constructs the fuzzy logic system."""
        
        # Antecedents/Inputs
        # atr_ratio represents the volatility level relative to price
        atr_ratio = ctrl.Antecedent(np.arange(0, 0.015, 0.0001), 'atr_ratio')
        
        # trend_strength from EMA slopes (-1 to 1)
        trend_strength = ctrl.Antecedent(np.arange(-1.0, 1.1, 0.1), 'trend_strength')
        
        # rsi level 0-100
        rsi_zone = ctrl.Antecedent(np.arange(0, 101, 1), 'rsi_zone')
        
        # Consequents/Outputs
        # market_state output: 1=ranging, 2=volatile, 3=weak_trend, 4=strong_trend
        state_output = ctrl.Consequent(np.arange(1, 5, 0.1), 'market_state')
        confidence = ctrl.Consequent(np.arange(0, 1.1, 0.1), 'confidence')
        
        # Define membership functions
        # atr_ratio
        atr_ratio['low'] = fuzz.trapmf(atr_ratio.universe, [0, 0, 0.002, 0.003])
        atr_ratio['medium'] = fuzz.trimf(atr_ratio.universe, [0.002, 0.004, 0.006])
        atr_ratio['high'] = fuzz.trapmf(atr_ratio.universe, [0.005, 0.008, 0.015, 0.015])
        
        # trend_strength
        trend_strength['down'] = fuzz.trapmf(trend_strength.universe, [-1.0, -1.0, -0.4, -0.2])
        trend_strength['neutral'] = fuzz.trapmf(trend_strength.universe, [-0.3, -0.1, 0.1, 0.3])
        trend_strength['up'] = fuzz.trapmf(trend_strength.universe, [0.2, 0.4, 1.0, 1.0])
        
        # rsi_zone
        rsi_zone['oversold'] = fuzz.trapmf(rsi_zone.universe, [0, 0, 30, 40])
        rsi_zone['neutral'] = fuzz.trapmf(rsi_zone.universe, [35, 45, 55, 65])
        rsi_zone['overbought'] = fuzz.trapmf(rsi_zone.universe, [60, 70, 100, 100])
        
        # market_state output membership
        state_output['ranging'] = fuzz.trimf(state_output.universe, [1, 1, 2])
        state_output['volatile'] = fuzz.trimf(state_output.universe, [1.5, 2, 2.5])
        state_output['weak_trend'] = fuzz.trimf(state_output.universe, [2, 3, 4])
        state_output['strong_trend'] = fuzz.trimf(state_output.universe, [3, 4, 4])
        
        # Confidence output membership
        confidence['low'] = fuzz.trimf(confidence.universe, [0, 0, 0.5])
        confidence['medium'] = fuzz.trimf(confidence.universe, [0.2, 0.5, 0.8])
        confidence['high'] = fuzz.trimf(confidence.universe, [0.5, 1.0, 1.0])
        
        # Define Rules
        rules = []
        
        # Rule 1: ranging market
        rules.append(ctrl.Rule(atr_ratio['low'] & trend_strength['neutral'] & rsi_zone['neutral'], (state_output['ranging'], confidence['high'])))
        rules.append(ctrl.Rule(atr_ratio['medium'] & trend_strength['neutral'] & rsi_zone['neutral'], (state_output['ranging'], confidence['medium'])))
        
        # Rule 2: volatile market
        rules.append(ctrl.Rule(atr_ratio['high'] & trend_strength['neutral'], (state_output['volatile'], confidence['high'])))
        
        # Rule 3: strong trend
        rules.append(ctrl.Rule(atr_ratio['high'] & (trend_strength['up'] | trend_strength['down']) & (rsi_zone['overbought'] | rsi_zone['oversold']), (state_output['strong_trend'], confidence['high'])))
        rules.append(ctrl.Rule(atr_ratio['medium'] & (trend_strength['up'] | trend_strength['down']), (state_output['strong_trend'], confidence['medium'])))
        
        # Rule 4: weak trend
        rules.append(ctrl.Rule(atr_ratio['low'] & (trend_strength['up'] | trend_strength['down']), (state_output['weak_trend'], confidence['medium'])))
        
        # Ensure system falls back safely on unhandled inputs (rare)
        rules.append(ctrl.Rule(atr_ratio['medium'] & rsi_zone['overbought'], (state_output['volatile'], confidence['low'])))

        system_ctrl = ctrl.ControlSystem(rules)
        return ctrl.ControlSystemSimulation(system_ctrl)

    def evaluate(self, current_atr_ratio: float, current_trend_strength: float, current_rsi: float) -> tuple[str, float]:
        """
        Evaluates current inputs and returns the predominant market state and confidence.
        """
        try:
            self.system.input['atr_ratio'] = current_atr_ratio
            self.system.input['trend_strength'] = current_trend_strength
            self.system.input['rsi_zone'] = current_rsi
            
            self.system.compute()
            
            state_val = self.system.output.get('market_state', 0)
            conf_val = self.system.output.get('confidence', 0)
            
            if state_val < 1.5:
                state_str = "ranging"
            elif state_val < 2.5:
                state_str = "volatile"
            elif state_val < 3.5:
                state_str = "weak_trend"
            else:
                state_str = "strong_trend"
                
            return state_str, conf_val

        except Exception as e:
            logger.error(f"Fuzzy evaluation error: {e}")
            return "volatile", 0.0 # Safe fallback
