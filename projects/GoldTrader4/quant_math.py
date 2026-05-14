"""
MS-FQTS Quantitative Math Engine
Semi-Deviation, Ensemble Volatility (GK + Parkinson), OBV + Trend.
"""
import logging

import numpy as np
import pandas as pd

import config

logger = logging.getLogger(__name__)


class QuantMathEngine:
    """Computes quantitative indicators for the fuzzy system."""

    def __init__(
        self,
        vol_window: int = None,
        semi_dev_window: int = None,
        obv_ema_period: int = None,
    ):
        self.vol_window = vol_window or config.VOLATILITY_WINDOW
        self.semi_dev_window = semi_dev_window or config.SEMI_DEV_WINDOW
        self.obv_ema_period = obv_ema_period or config.OBV_EMA_PERIOD

    # ─── Semi-Deviation (Downside Risk) ──────────────────────────────

    def semi_deviation(self, df: pd.DataFrame) -> float:
        """
        Standard deviation of strictly negative returns
        over a rolling window. Measures downside risk.
        """
        returns = df["close"].pct_change().dropna()

        if len(returns) < self.semi_dev_window:
            logger.warning("Insufficient data for semi_deviation (%d bars)", len(returns))
            return 0.0

        window_returns = returns.iloc[-self.semi_dev_window:]
        negative_returns = window_returns[window_returns < 0]

        if len(negative_returns) < 2:
            return 0.0

        sd = float(negative_returns.std())
        logger.debug("Semi-Deviation: %.6f (from %d negative returns)", sd, len(negative_returns))
        return sd

    # ─── Garman-Klass Volatility ─────────────────────────────────────

    def garman_klass_vol(self, df: pd.DataFrame) -> pd.Series:
        """
        Garman-Klass volatility estimator using OHLC data.
        GK = sqrt( (1/n) * sum[ 0.5*(ln(H/L))^2 - (2*ln2-1)*(ln(C/O))^2 ] )
        """
        log_hl = np.log(df["high"] / df["low"])
        log_co = np.log(df["close"] / df["open"])

        gk_component = 0.5 * log_hl**2 - (2 * np.log(2) - 1) * log_co**2

        gk_vol = gk_component.rolling(window=self.vol_window).mean().apply(
            lambda x: np.sqrt(max(x, 0))
        )
        return gk_vol

    # ─── Parkinson Volatility ────────────────────────────────────────

    def parkinson_vol(self, df: pd.DataFrame) -> pd.Series:
        """
        Parkinson volatility estimator using High-Low range.
        PV = sqrt( (1 / (4*n*ln2)) * sum[ (ln(H/L))^2 ] )
        """
        log_hl_sq = np.log(df["high"] / df["low"]) ** 2
        factor = 1 / (4 * np.log(2))

        pk_vol = (factor * log_hl_sq).rolling(window=self.vol_window).mean().apply(
            lambda x: np.sqrt(max(x, 0))
        )
        return pk_vol

    # ─── Ensemble Volatility ─────────────────────────────────────────

    def ensemble_volatility(self, df: pd.DataFrame) -> float:
        """Average of Garman-Klass and Parkinson volatility (latest value)."""
        gk = self.garman_klass_vol(df)
        pk = self.parkinson_vol(df)

        ensemble = (gk + pk) / 2

        latest = ensemble.dropna()
        if latest.empty:
            logger.warning("Ensemble volatility returned NaN, insufficient data")
            return 0.0

        val = float(latest.iloc[-1])
        logger.debug("Ensemble Volatility: %.6f (GK=%.6f, PK=%.6f)", val, float(gk.iloc[-1]), float(pk.iloc[-1]))
        return val

    # ─── On-Balance Volume ───────────────────────────────────────────

    def obv(self, df: pd.DataFrame) -> pd.Series:
        """Classic On-Balance Volume calculation."""
        close_diff = df["close"].diff()
        volume = df["volume"].astype(float)

        obv_values = pd.Series(0.0, index=df.index)

        for i in range(1, len(df)):
            if close_diff.iloc[i] > 0:
                obv_values.iloc[i] = obv_values.iloc[i - 1] + volume.iloc[i]
            elif close_diff.iloc[i] < 0:
                obv_values.iloc[i] = obv_values.iloc[i - 1] - volume.iloc[i]
            else:
                obv_values.iloc[i] = obv_values.iloc[i - 1]

        return obv_values

    # ─── OBV Trend ───────────────────────────────────────────────────

    def obv_trend(self, df: pd.DataFrame) -> str:
        """
        Determine OBV trend using 3-period EMA.
        Returns: 'ACCUMULATION', 'LIQUIDATION', or 'NEUTRAL'.
        """
        obv_series = self.obv(df)
        obv_ema = obv_series.ewm(span=self.obv_ema_period, adjust=False).mean()

        if len(obv_ema) < 3:
            return "NEUTRAL"

        slope = obv_ema.iloc[-1] - obv_ema.iloc[-3]

        if slope > 0:
            trend = "ACCUMULATION"
        elif slope < 0:
            trend = "LIQUIDATION"
        else:
            trend = "NEUTRAL"

        logger.debug("OBV Trend: %s (slope=%.2f)", trend, slope)
        return trend

    # ─── OBV Flow Score ──────────────────────────────────────────────

    def obv_flow_score(self, df: pd.DataFrame) -> float:
        """
        Normalized OBV flow score for fuzzy input.
        Returns value in [-1, 1] range.
        """
        obv_series = self.obv(df)
        obv_ema = obv_series.ewm(span=self.obv_ema_period, adjust=False).mean()

        if len(obv_ema) < self.vol_window:
            trend = self.obv_trend(df)
            return {"ACCUMULATION": 0.5, "LIQUIDATION": -0.5, "NEUTRAL": 0.0}[trend]

        recent = obv_ema.iloc[-self.vol_window:]
        obv_range = recent.max() - recent.min()

        if obv_range == 0:
            return 0.0

        normalized = (obv_ema.iloc[-1] - recent.mean()) / (obv_range / 2)
        return float(np.clip(normalized, -1.0, 1.0))

    # ─── Compute All ─────────────────────────────────────────────────

    def compute_all(self, df: pd.DataFrame) -> dict:
        """Compute all indicators at once."""
        sd = self.semi_deviation(df)
        ev = self.ensemble_volatility(df)
        trend = self.obv_trend(df)
        flow = self.obv_flow_score(df)

        results = {
            "semi_deviation": sd,
            "ensemble_volatility": ev,
            "obv_trend": trend,
            "obv_flow_score": flow,
        }

        logger.info(
            "QuantMath | SemiDev=%.6f | EnsVol=%.6f | OBV=%s (%.3f)",
            sd, ev, trend, flow,
        )
        return results
