"""
MS-FQTS Fuzzy Logic Brain
Fuzzy Inference System for Gold trading signals using scikit-fuzzy.
"""
import logging

import numpy as np
import skfuzzy as fuzz
from skfuzzy import control as ctrl

import config

logger = logging.getLogger(__name__)


class FuzzyBrain:
    """
    Fuzzy Inference System producing a Crisp Score (Z*) from 0-100.
    Inputs: Term Structure, Real Rates, OBV Flow, Tail Risk.
    Output: Signal direction and confidence.
    """

    def __init__(self):
        self._build_system()

    def _build_system(self):
        """Construct antecedents, consequent, rules, and control system."""

        # ─── Antecedents ──────────────────────────────────────────────

        self.term_structure = ctrl.Antecedent(
            np.linspace(-2, 2, 500), "Term_Structure"
        )
        self.real_rates = ctrl.Antecedent(
            np.linspace(-3, 3, 500), "Real_Rates"
        )
        self.obv_flow = ctrl.Antecedent(
            np.linspace(-1, 1, 500), "OBV_Flow"
        )
        self.tail_risk = ctrl.Antecedent(
            np.linspace(0, 5, 500), "Tail_Risk"
        )

        # ─── Antecedent Membership Functions ──────────────────────────

        # Term Structure: negative=backwardation, positive=contango
        self.term_structure["BACKWARDATION"] = fuzz.trimf(
            self.term_structure.universe, [-2, -2, -0.3]
        )
        self.term_structure["FLAT"] = fuzz.trimf(
            self.term_structure.universe, [-0.5, 0, 0.5]
        )
        self.term_structure["STEEP_CONTANGO"] = fuzz.trimf(
            self.term_structure.universe, [0.3, 2, 2]
        )

        # Real Rates: negative=bullish gold, positive=bearish gold
        self.real_rates["FALLING_NEGATIVE"] = fuzz.trimf(
            self.real_rates.universe, [-3, -3, -0.5]
        )
        self.real_rates["NEUTRAL"] = fuzz.gaussmf(
            self.real_rates.universe, 0, 0.5
        )
        self.real_rates["RISING_POSITIVE"] = fuzz.trimf(
            self.real_rates.universe, [0.5, 3, 3]
        )

        # OBV Flow: -1=liquidation, +1=accumulation
        self.obv_flow["LIQUIDATION"] = fuzz.trimf(
            self.obv_flow.universe, [-1, -1, -0.2]
        )
        self.obv_flow["NEUTRAL"] = fuzz.gaussmf(
            self.obv_flow.universe, 0, 0.2
        )
        self.obv_flow["ACCUMULATION"] = fuzz.trimf(
            self.obv_flow.universe, [0.2, 1, 1]
        )

        # Tail Risk (Semi-Deviation): 0=low, 5=extreme
        self.tail_risk["LOW"] = fuzz.trimf(
            self.tail_risk.universe, [0, 0, 1.5]
        )
        self.tail_risk["MED"] = fuzz.trimf(
            self.tail_risk.universe, [1.0, 2.5, 4.0]
        )
        self.tail_risk["HIGH"] = fuzz.trimf(
            self.tail_risk.universe, [3.0, 5, 5]
        )

        # ─── Consequent ──────────────────────────────────────────────

        self.signal = ctrl.Consequent(
            np.linspace(0, 100, 500), "Signal", defuzzify_method="centroid"
        )

        self.signal["STRONG_SELL"] = fuzz.trimf(self.signal.universe, [0, 10, 25])
        self.signal["SELL"] = fuzz.trimf(self.signal.universe, [15, 30, 45])
        self.signal["HOLD"] = fuzz.trimf(self.signal.universe, [40, 50, 60])
        self.signal["BUY"] = fuzz.trimf(self.signal.universe, [55, 70, 85])
        self.signal["STRONG_BUY"] = fuzz.trimf(self.signal.universe, [75, 90, 100])

        # ─── Rules ────────────────────────────────────────────────────

        # Rule 1: Backwardation Squeeze
        rule1 = ctrl.Rule(
            self.term_structure["BACKWARDATION"] & self.obv_flow["ACCUMULATION"],
            self.signal["STRONG_BUY"],
        )

        # Rule 2: Contango Trap
        rule2 = ctrl.Rule(
            self.term_structure["STEEP_CONTANGO"] & self.real_rates["RISING_POSITIVE"],
            self.signal["STRONG_SELL"],
        )

        # Rule 3: Macro Bull
        rule3 = ctrl.Rule(
            self.real_rates["FALLING_NEGATIVE"]
            & self.obv_flow["ACCUMULATION"]
            & self.tail_risk["LOW"],
            self.signal["BUY"],
        )

        # Rule 4: High tail risk = uncertainty → HOLD, not SHORT
        rule4 = ctrl.Rule(
            self.tail_risk["HIGH"],
            self.signal["HOLD"],
        )

        # Rule 5: Falling rates + neutral flow → mild buy
        rule5 = ctrl.Rule(
            self.real_rates["FALLING_NEGATIVE"] & self.obv_flow["NEUTRAL"],
            self.signal["BUY"],
        )

        # Rule 6: Rising rates + liquidation → sell
        rule6 = ctrl.Rule(
            self.real_rates["RISING_POSITIVE"] & self.obv_flow["LIQUIDATION"],
            self.signal["SELL"],
        )

        # Rule 7: Flat everything → hold
        rule7 = ctrl.Rule(
            self.term_structure["FLAT"]
            & self.real_rates["NEUTRAL"]
            & self.tail_risk["LOW"],
            self.signal["HOLD"],
        )

        # Rule 8: Backwardation + low/med risk + neutral flow → buy
        rule8 = ctrl.Rule(
            self.term_structure["BACKWARDATION"]
            & self.tail_risk["LOW"]
            & self.obv_flow["NEUTRAL"],
            self.signal["BUY"],
        )

        # Rule 9: Medium tail risk + liquidation → cautious sell
        rule9 = ctrl.Rule(
            self.tail_risk["MED"] & self.obv_flow["LIQUIDATION"],
            self.signal["SELL"],
        )

        # Rule 10: Contango + accumulation + low risk → hold (conflicting macro)
        rule10 = ctrl.Rule(
            self.term_structure["STEEP_CONTANGO"]
            & self.obv_flow["ACCUMULATION"]
            & self.tail_risk["LOW"],
            self.signal["HOLD"],
        )

        # Rule 11: Backwardation + med tail risk + accumulation → buy (trending up)
        rule11 = ctrl.Rule(
            self.term_structure["BACKWARDATION"]
            & self.tail_risk["MED"]
            & self.obv_flow["ACCUMULATION"],
            self.signal["BUY"],
        )

        # Rule 12: Neutral rates + accumulation → buy (momentum)
        rule12 = ctrl.Rule(
            self.real_rates["NEUTRAL"] & self.obv_flow["ACCUMULATION"],
            self.signal["BUY"],
        )

        # Rule 13: Rising rates + accumulation → hold (conflicting: fund outflow vs demand)
        rule13 = ctrl.Rule(
            self.real_rates["RISING_POSITIVE"] & self.obv_flow["ACCUMULATION"],
            self.signal["HOLD"],
        )

        # Rule 14: Neutral rates + liquidation → sell
        rule14 = ctrl.Rule(
            self.real_rates["NEUTRAL"] & self.obv_flow["LIQUIDATION"],
            self.signal["SELL"],
        )

        # Rule 15: Rising rates + neutral OBV → cautious sell (P0 fix: uncovered region)
        rule15 = ctrl.Rule(
            self.real_rates["RISING_POSITIVE"] & self.obv_flow["NEUTRAL"],
            self.signal["SELL"],
        )

        # Rule 16: Backwardation + rising rates + med risk → hold (conflicting macro)
        rule16 = ctrl.Rule(
            self.term_structure["BACKWARDATION"]
            & self.real_rates["RISING_POSITIVE"]
            & self.tail_risk["MED"],
            self.signal["HOLD"],
        )

        # Rule 17: Fallback — medium tail risk + neutral rates → hold
        rule17 = ctrl.Rule(
            self.tail_risk["MED"] & self.real_rates["NEUTRAL"],
            self.signal["HOLD"],
        )

        # ─── Control System ──────────────────────────────────────────

        self._ctrl_system = ctrl.ControlSystem([
            rule1, rule2, rule3, rule4, rule5,
            rule6, rule7, rule8, rule9, rule10,
            rule11, rule12, rule13, rule14,
            rule15, rule16, rule17,
        ])
        self._simulation = ctrl.ControlSystemSimulation(self._ctrl_system)

        logger.info("FuzzyBrain initialized with %d rules", 17)


    # ─── Evaluation ──────────────────────────────────────────────────

    def evaluate(
        self,
        term_structure: float,
        real_rates: float,
        obv_flow: float,
        tail_risk: float,
    ) -> dict:
        """
        Run fuzzy inference and return crisp score + direction.

        Args:
            term_structure: [-2, 2] negative=backwardation, positive=contango
            real_rates: [-3, 3] US 10Y TIPS yield
            obv_flow: [-1, 1] normalized OBV flow
            tail_risk: [0, 5] semi-deviation scaled

        Returns:
            dict with keys: z_star, direction, confidence
        """
        ts_clamped = float(np.clip(term_structure, -2, 2))
        rr_clamped = float(np.clip(real_rates, -3, 3))
        obv_clamped = float(np.clip(obv_flow, -1, 1))
        tr_clamped = float(np.clip(tail_risk, 0, 5))

        try:
            self._simulation.input["Term_Structure"] = ts_clamped
            self._simulation.input["Real_Rates"] = rr_clamped
            self._simulation.input["OBV_Flow"] = obv_clamped
            self._simulation.input["Tail_Risk"] = tr_clamped

            self._simulation.compute()

            z_star = float(self._simulation.output["Signal"])
        except Exception as e:
            logger.error("Fuzzy inference failed: %s | Inputs: TS=%.3f RR=%.3f OBV=%.3f TR=%.3f",
                         e, ts_clamped, rr_clamped, obv_clamped, tr_clamped)
            z_star = 50.0

        if z_star > config.LONG_THRESHOLD:
            direction = "LONG"
        elif z_star < config.SHORT_THRESHOLD:
            direction = "SHORT"
        else:
            direction = "FLAT"

        confidence = abs(z_star - 50) / 50

        result = {
            "z_star": round(z_star, 2),
            "direction": direction,
            "confidence": round(confidence, 4),
        }

        logger.info(
            "FuzzyBrain | Z*=%.2f | Direction=%s | Confidence=%.2f%% | "
            "Inputs: TS=%.3f RR=%.3f OBV=%.3f TR=%.3f",
            z_star, direction, confidence * 100,
            ts_clamped, rr_clamped, obv_clamped, tr_clamped,
        )

        # Reset simulation for next call
        self._simulation = ctrl.ControlSystemSimulation(self._ctrl_system)

        return result
