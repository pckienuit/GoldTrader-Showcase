"""
FuzzyBrain v3 — Setup Quality Scorer.

ROLE: Assess WHETHER conditions are good enough to trade (quality gate).
      NOT predict direction (that's ClusterEngine's job).

Inputs (5, ZERO overlap with ClusterEngine):
  1. Volatility_Regime  [0, 5]   — GK+Parkinson ensemble (H1)
  2. Tail_Risk          [0, 5]   — Semi-deviation (M30)
  3. Tick_Activity_Flow [-1, 1]  — OBV normalised, tick-quality discounted
  4. ADX_Strength       [0, 60]  — ADX (M30)
  5. Tick_Activity_Spike [0, 3]  — Vol anomaly ratio, tick-quality discounted

Output:
  Setup_Quality [0, 100], mapped to 5 MFs: POOR / BELOW_AVG / AVERAGE / GOOD / EXCELLENT

Returns:
  quality_score: float [0, 100]
  confidence:    float [0, 1]  — ngưỡng mờ thực: normalized area of aggregated output MF.
                                 High area = many rules fired strongly = high confidence.
                                 Low area  = weak/ambiguous input = low confidence.
"""

from __future__ import annotations

import logging
import numpy as np

try:
    import skfuzzy as fuzz
    from skfuzzy import control as ctrl
    _SKFUZZY_OK = True
except ImportError:  # pragma: no cover
    _SKFUZZY_OK = False

logger = logging.getLogger(__name__)


# ─── Universe definitions ──────────────────────────────────────────────────────

_UNI_VOL    = np.linspace(0, 5, 100)      # [0, 5]
_UNI_TAIL   = np.linspace(0, 5, 100)      # [0, 5]
_UNI_FLOW   = np.linspace(-1, 1, 200)     # [-1, 1]
_UNI_ADX    = np.linspace(0, 60, 200)     # [0, 60]
_UNI_SPIKE  = np.linspace(0, 3, 100)      # [0, 3]
_UNI_QUAL   = np.linspace(0, 100, 400)    # [0, 100]


def _build_fuzzy_system():
    """Build and cache the Mamdani fuzzy control system."""
    # ── Antecedents ──────────────────────────────────────────────────────────
    vol    = ctrl.Antecedent(_UNI_VOL,   "Volatility_Regime")
    tail   = ctrl.Antecedent(_UNI_TAIL,  "Tail_Risk")
    flow   = ctrl.Antecedent(_UNI_FLOW,  "Tick_Activity_Flow")
    adx_in = ctrl.Antecedent(_UNI_ADX,   "ADX_Strength")
    spike  = ctrl.Antecedent(_UNI_SPIKE, "Tick_Activity_Spike")

    # ── Consequent ───────────────────────────────────────────────────────────
    quality = ctrl.Consequent(_UNI_QUAL, "Setup_Quality", defuzzify_method="centroid")

    # ─── Membership Functions: Volatility_Regime ────────────────────────────
    # LOW [0,2], MEDIUM [1,4], HIGH [3,5]
    vol["LOW"]    = fuzz.trimf(_UNI_VOL, [0.0, 0.0, 2.0])
    vol["MEDIUM"] = fuzz.trimf(_UNI_VOL, [1.0, 2.5, 4.0])
    vol["HIGH"]   = fuzz.trimf(_UNI_VOL, [3.0, 5.0, 5.0])

    # ─── Membership Functions: Tail_Risk ────────────────────────────────────
    # LOW [0,2], MEDIUM [1,4], HIGH [3,5]
    tail["LOW"]    = fuzz.trimf(_UNI_TAIL, [0.0, 0.0, 2.0])
    tail["MEDIUM"] = fuzz.trimf(_UNI_TAIL, [1.0, 2.5, 4.0])
    tail["HIGH"]   = fuzz.trimf(_UNI_TAIL, [3.0, 5.0, 5.0])

    # ─── Membership Functions: Tick_Activity_Flow ───────────────────────────
    # NEGATIVE [-1,-0.2], NEUTRAL [-0.4,0.4], POSITIVE [0.2,1]
    flow["NEGATIVE"] = fuzz.trimf(_UNI_FLOW, [-1.0, -1.0, -0.2])
    flow["NEUTRAL"]  = fuzz.trimf(_UNI_FLOW, [-0.4,  0.0,  0.4])
    flow["POSITIVE"] = fuzz.trimf(_UNI_FLOW, [ 0.2,  1.0,  1.0])

    # ─── Membership Functions: ADX_Strength ─────────────────────────────────
    # WEAK [0,20], MODERATE [15,40], STRONG [30,60]
    adx_in["WEAK"]     = fuzz.trimf(_UNI_ADX, [ 0.0,  0.0, 20.0])
    adx_in["MODERATE"] = fuzz.trimf(_UNI_ADX, [15.0, 27.5, 40.0])
    adx_in["STRONG"]   = fuzz.trimf(_UNI_ADX, [30.0, 60.0, 60.0])

    # ─── Membership Functions: Tick_Activity_Spike ──────────────────────────
    # LOW [0,1.2], NORMAL [0.8,1.8], HIGH [1.5,3]
    spike["LOW"]    = fuzz.trimf(_UNI_SPIKE, [0.0, 0.0, 1.2])
    spike["NORMAL"] = fuzz.trimf(_UNI_SPIKE, [0.8, 1.3, 1.8])
    spike["HIGH"]   = fuzz.trimf(_UNI_SPIKE, [1.5, 3.0, 3.0])

    # ─── Membership Functions: Setup_Quality ────────────────────────────────
    quality["POOR"]       = fuzz.trimf(_UNI_QUAL, [  0,   0,  30])
    quality["BELOW_AVG"]  = fuzz.trimf(_UNI_QUAL, [ 15,  30,  50])
    quality["AVERAGE"]    = fuzz.trimf(_UNI_QUAL, [ 35,  50,  65])
    quality["GOOD"]       = fuzz.trimf(_UNI_QUAL, [ 50,  70,  85])
    quality["EXCELLENT"]  = fuzz.trimf(_UNI_QUAL, [ 70, 100, 100])

    # ─── Rules (18 rules — quality gate, NOT direction) ─────────────────────
    rules = [
        # R1-R3: ADX STRONG + controlled vol → best setups
        ctrl.Rule(adx_in["STRONG"] & vol["MEDIUM"] & tail["LOW"],
                  quality["EXCELLENT"]),
        ctrl.Rule(adx_in["STRONG"] & vol["LOW"] & tail["LOW"],
                  quality["EXCELLENT"]),
        ctrl.Rule(adx_in["STRONG"] & vol["HIGH"] & tail["HIGH"],
                  quality["POOR"]),          # High vol + high tail = dangerous

        # R4-R6: ADX MODERATE → GOOD if risk is controlled
        ctrl.Rule(adx_in["MODERATE"] & tail["LOW"] & spike["NORMAL"],
                  quality["GOOD"]),
        ctrl.Rule(adx_in["MODERATE"] & tail["MEDIUM"] & vol["MEDIUM"],
                  quality["AVERAGE"]),
        ctrl.Rule(adx_in["MODERATE"] & tail["HIGH"],
                  quality["BELOW_AVG"]),

        # R7-R9: ADX WEAK → trend absent → poor setup
        ctrl.Rule(adx_in["WEAK"] & flow["NEUTRAL"],
                  quality["POOR"]),
        ctrl.Rule(adx_in["WEAK"] & spike["LOW"],
                  quality["POOR"]),
        ctrl.Rule(adx_in["WEAK"] & spike["HIGH"] & tail["LOW"],
                  quality["BELOW_AVG"]),     # activity spike without trend

        # R10-R12: Tail risk rules
        ctrl.Rule(tail["HIGH"] & vol["HIGH"],
                  quality["POOR"]),
        ctrl.Rule(tail["HIGH"] & adx_in["STRONG"],
                  quality["BELOW_AVG"]),     # Strong trend but risky
        ctrl.Rule(tail["LOW"] & adx_in["MODERATE"] & flow["POSITIVE"],
                  quality["GOOD"]),

        # R13-R15: Tick activity (flow + spike combined)
        ctrl.Rule(flow["POSITIVE"] & spike["NORMAL"] & adx_in["STRONG"],
                  quality["EXCELLENT"]),
        ctrl.Rule(flow["NEGATIVE"] & spike["NORMAL"] & adx_in["STRONG"],
                  quality["EXCELLENT"]),     # Strong directional flow → good setup
        ctrl.Rule(flow["NEUTRAL"] & spike["LOW"] & adx_in["WEAK"],
                  quality["POOR"]),

        # R16-R18: Vol regime rules
        ctrl.Rule(vol["LOW"] & tail["LOW"] & adx_in["MODERATE"],
                  quality["GOOD"]),
        ctrl.Rule(vol["HIGH"] & spike["HIGH"],
                  quality["BELOW_AVG"]),     # Too chaotic
        ctrl.Rule(vol["MEDIUM"] & adx_in["MODERATE"] & tail["MEDIUM"],
                  quality["AVERAGE"]),

        # R19-R21: Catch-all rules (prevent 'no rules fired' crash)
        # These fire weakly for any combination not covered above
        ctrl.Rule(adx_in["MODERATE"],
                  quality["AVERAGE"]),
        ctrl.Rule(adx_in["STRONG"],
                  quality["GOOD"]),
        ctrl.Rule(adx_in["WEAK"],
                  quality["BELOW_AVG"]),
    ]

    system = ctrl.ControlSystem(rules)
    return ctrl.ControlSystemSimulation(system)


# ─── Module-level cached simulation ───────────────────────────────────────────

_sim = None

# Max possible area of the output universe (membership=1 everywhere)
# _UNI_QUAL spans [0, 100] → max_area = 100.0
_MAX_OUTPUT_AREA = float(_UNI_QUAL[-1] - _UNI_QUAL[0])  # = 100.0


def _get_sim():
    global _sim
    if _sim is None:
        if not _SKFUZZY_OK:
            raise RuntimeError("scikit-fuzzy not installed. Run: pip install scikit-fuzzy")
        _sim = _build_fuzzy_system()
    return _sim


def _compute_firing_strength(sim) -> float:
    """
    Ngưỡng mờ thực: diện tích MF đầu ra tổng hợp chuẩn hóa.

    Tái tạo aggregated output MF từ term.cuts (skfuzzy internal):
      - term.cuts[sim] → dict {rule_id: activation_level}
      - Implication: fmin(activation, term.mf)
      - Aggregation:  fmax across all terms  (Mamdani max-aggregation)
      - Firing strength = area(agg_mf) / max_possible_area

    Diện tích lớn = nhiều rules fired mạnh  → confidence cao
    Diện tích nhỏ = rules yếu / không khớp → confidence thấp

    Returns float [0, 1].
    """
    try:
        qual = next(
            c for c in sim.ctrl.consequents
            if c.label == "Setup_Quality"
        )
        agg_mf = np.zeros_like(qual.universe)
        for term in qual.terms.values():
            cuts_dict = term.cuts[sim]   # {rule_id: cut_level}
            if not cuts_dict:
                continue
            # Max activation of this term across all rules that affected it
            max_cut = max(float(v) for v in cuts_dict.values())
            # Min-implication then max-aggregation
            agg_mf = np.fmax(agg_mf, np.fmin(max_cut, term.mf))

        area = float(np.trapezoid(agg_mf, qual.universe))
        return float(np.clip(area / _MAX_OUTPUT_AREA, 0.0, 1.0))
    except Exception:
        return 0.0


# ─── Public API ───────────────────────────────────────────────────────────────

def infer(
    volatility_regime: float,
    tail_risk: float,
    tick_activity_flow: float,
    adx_strength: float,
    tick_activity_spike: float,
) -> tuple[float, float]:
    """
    Run fuzzy inference for setup quality.

    Args:
        volatility_regime:    [0, 5]   — ensemble vol (H1)
        tail_risk:            [0, 5]   — semi-deviation (M30)
        tick_activity_flow:   [-1, 1]  — OBV flow, tick-quality discounted
        adx_strength:         [0, 60]  — ADX (M30)
        tick_activity_spike:  [0, 3]   — vol anomaly ratio

    Returns:
        (quality_score, confidence)
        quality_score: float [0, 100]
        confidence:    float [0, 1]  — ngưỡng mờ thực:
                       normalized area of aggregated output MF.
                       Measures HOW STRONGLY the system fired, not just
                       how far the score is from 50.
    """
    sim = _get_sim()

    # Clamp inputs to universe bounds
    sim.input["Volatility_Regime"]    = float(np.clip(volatility_regime,   0.0, 5.0))
    sim.input["Tail_Risk"]            = float(np.clip(tail_risk,           0.0, 5.0))
    sim.input["Tick_Activity_Flow"]   = float(np.clip(tick_activity_flow, -1.0, 1.0))
    sim.input["ADX_Strength"]         = float(np.clip(adx_strength,        0.0, 60.0))
    sim.input["Tick_Activity_Spike"]  = float(np.clip(tick_activity_spike, 0.0, 3.0))

    try:
        sim.compute()
        score = float(sim.output["Setup_Quality"])
        # Ngưỡng mờ thực: normalized aggregated output MF area
        confidence = _compute_firing_strength(sim)
    except Exception as exc:
        logger.debug("FuzzyBrain inference edge case: %s — returning neutral", exc)
        score = 50.0
        confidence = 0.0

    logger.debug(
        "FuzzyBrain: vol=%.2f tail=%.2f flow=%.3f adx=%.1f spike=%.2f "
        "→ quality=%.1f firing_strength=%.3f",
        volatility_regime, tail_risk, tick_activity_flow,
        adx_strength, tick_activity_spike, score, confidence,
    )

    return score, confidence


def infer_from_dict(inputs: dict[str, float]) -> tuple[float, float]:
    """Convenience wrapper accepting a dict (output of compute_fuzzy_inputs)."""
    return infer(
        volatility_regime=inputs["Volatility_Regime"],
        tail_risk=inputs["Tail_Risk"],
        tick_activity_flow=inputs["Tick_Activity_Flow"],
        adx_strength=inputs["ADX_Strength"],
        tick_activity_spike=inputs["Tick_Activity_Spike"],
    )
