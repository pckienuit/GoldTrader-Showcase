import yaml
from pathlib import Path
from loguru import logger
from learning.performance_tracker import PerformanceTracker

# Known strategy names produced by the strategies layer.
# FuzzyLearner uses these to aggregate cross-strategy stats per market state.
_ALL_STRATEGY_NAMES = [
    "Dual Momentum",
    "HF Scalping",
    "Range Fade",
    "Grid Trading",
]


class FuzzyLearner:
    def __init__(self, tracker: PerformanceTracker, rules_path: str = "config/fuzzy_rules.yaml"):
        self.tracker = tracker
        self.rules_path = Path(rules_path)
        self.weights = self._load_weights()
        self.evaluation_interval = 20  # Evaluate every N trades

    # ------------------------------------------------------------------ #
    # Weight persistence                                                   #
    # ------------------------------------------------------------------ #

    def _load_weights(self) -> dict:
        """Load fuzzy rule weights from YAML file. Initialize if not exists."""
        if not self.rules_path.exists():
            default_weights = {
                "rule_ranging": 0.5,
                "rule_volatile": 0.5,
                "rule_weak_trend": 0.5,
                "rule_strong_trend": 0.5,
            }
            self._save_weights(default_weights)
            return default_weights

        try:
            with open(self.rules_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f)
        except Exception as e:
            logger.error(f"Failed to load fuzzy weights: {e}")
            return {"rule_ranging": 0.5, "rule_volatile": 0.5, "rule_weak_trend": 0.5, "rule_strong_trend": 0.5}

    def _save_weights(self, weights: dict):
        """Save updated weights to YAML."""
        try:
            self.rules_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.rules_path, "w", encoding="utf-8") as f:
                yaml.dump(weights, f, default_flow_style=False)
            logger.info("Fuzzy rule weights updated successfully.")
        except Exception as e:
            logger.error(f"Failed to save fuzzy weights: {e}")

    # ------------------------------------------------------------------ #
    # FuzzyEngine integration                                              #
    # ------------------------------------------------------------------ #

    def apply_weights_to_engine(self, fuzzy_engine) -> None:
        """
        Inject current weights into the FuzzyEngine as confidence multipliers.

        The approach: scale the *confidence* output membership functions by the
        per-state weight so that states with low win-rate produce lower confidence
        scores, causing MarketClassifier to trust them less.

        Called by MarketClassifier.classify() after engine.evaluate().
        """
        self._fuzzy_engine_ref = fuzzy_engine

    def scale_confidence(self, market_state: str, raw_confidence: float) -> float:
        """
        Apply the learned weight for the given market_state to the raw
        fuzzy confidence output.  This is the injection point that actually
        makes weights affect downstream behaviour.

        Usage in MarketClassifier:
            fuzzy_state, raw_conf = self.fuzzy_engine.evaluate(...)
            scaled_conf = self.learner.scale_confidence(fuzzy_state, raw_conf)
        """
        rule_key = f"rule_{market_state}"
        weight = self.weights.get(rule_key, 0.5)
        # Normalise weight from [0.1, 0.9] → [0.2, 1.0] multiplier range
        multiplier = 0.2 + weight * 0.8  # at weight=0.5 → multiplier=0.6
        scaled = min(1.0, raw_confidence * multiplier)
        return round(scaled, 4)

    # ------------------------------------------------------------------ #
    # Learning loop                                                        #
    # ------------------------------------------------------------------ #

    def _aggregate_stats_for_state(self, market_state: str) -> dict:
        """
        Aggregate win-rate and trade count across ALL known strategies
        for a given market_state.

        Bug fix: previously called get_strategy_stats("ALL", ...) which never
        matched any real strategy name.  Now iterates each known strategy.
        """
        total_trades = 0
        total_wins = 0
        gross_profit = 0.0
        gross_loss = 0.0

        for strategy_name in _ALL_STRATEGY_NAMES:
            stats = self.tracker.get_strategy_stats(strategy_name, market_state=market_state)
            n = stats.get("total_trades", 0)
            if n == 0:
                continue
            wr = stats.get("win_rate", 0.0)
            pf = stats.get("profit_factor", 0.0)

            wins = round(wr * n)
            total_wins += wins
            total_trades += n

            # Reconstruct gross P&L for profit factor aggregation
            # Approximate: if profit_factor = GP/GL and GP+GL = n units
            if pf > 0 and pf != float("inf"):
                gp = pf / (1 + pf) * n
                gl = 1 / (1 + pf) * n
            else:
                gp = wins
                gl = n - wins

            gross_profit += gp
            gross_loss += gl

        if total_trades == 0:
            return {"win_rate": 0.0, "total_trades": 0, "profit_factor": 0.0}

        agg_wr = total_wins / total_trades
        agg_pf = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")

        return {
            "win_rate": agg_wr,
            "total_trades": total_trades,
            "profit_factor": agg_pf,
        }

    def evaluate_and_update(self, trades_count: int):
        """
        Main learning loop. Called every N new trades.
        Adjusts weights of fuzzy inference based on recent performance.
        """
        if trades_count % self.evaluation_interval != 0:
            return

        logger.info(f"Initiating Fuzzy self-learning cycle at trade count {trades_count}...")

        states = ["ranging", "volatile", "weak_trend", "strong_trend"]

        for state in states:
            stats = self._aggregate_stats_for_state(state)

            if stats["total_trades"] < 5:
                logger.debug(f"Rule [{state}]: not enough data ({stats['total_trades']} trades). Skipping.")
                continue

            win_rate = stats["win_rate"]
            rule_key = f"rule_{state}"
            current_weight = self.weights.get(rule_key, 0.5)

            if win_rate >= 0.55:
                new_weight = min(0.9, current_weight + 0.05)
                logger.info(f"Rule [{state}] weight ↑: {current_weight:.2f} → {new_weight:.2f} (WR: {win_rate:.2%})")
            elif win_rate <= 0.45:
                new_weight = max(0.1, current_weight - 0.05)
                logger.info(f"Rule [{state}] weight ↓: {current_weight:.2f} → {new_weight:.2f} (WR: {win_rate:.2%})")
            else:
                new_weight = current_weight
                logger.debug(f"Rule [{state}] weight ↔: {current_weight:.2f} (WR: {win_rate:.2%})")

            self.weights[rule_key] = new_weight

        self._save_weights(self.weights)
