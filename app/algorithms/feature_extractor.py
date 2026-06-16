from typing import List, Optional, Dict, Any
from dataclasses import dataclass, field

import numpy as np
from scipy import stats

from app.config.hyperparams import hyperparams
from app.models.error_codes import BusinessException, ErrorCode


@dataclass
class TimeDomainFeatures:
    mean: float = 0.0
    std: float = 0.0
    variance: float = 0.0
    max: float = 0.0
    min: float = 0.0
    peak_to_peak: float = 0.0
    rms: float = 0.0
    p05: float = 0.0
    p25: float = 0.0
    p50: float = 0.0
    p75: float = 0.0
    p95: float = 0.0
    iqr: float = 0.0
    skewness: float = 0.0
    kurtosis: float = 0.0
    rate_of_change_mean: float = 0.0
    rate_of_change_std: float = 0.0
    crest_factor: float = 0.0
    waveform_index: float = 0.0
    impulse_index: float = 0.0
    margin_index: float = 0.0
    sample_count: int = 0

    def to_dict(self) -> Dict[str, float]:
        return {
            k: round(v, 6) if isinstance(v, float) else v
            for k, v in self.__dict__.items()
        }


class TimeDomainFeatureExtractor:
    def __init__(self):
        feat_cfg = hyperparams.features
        self.sample_rate = feat_cfg.get("sample_rate_hz", 10)
        self.stat_window = feat_cfg.get("stat_window_seconds", 60)
        self.enabled_features = feat_cfg.get(
            "features",
            [
                "mean",
                "std",
                "max",
                "min",
                "p95",
                "p05",
                "rms",
                "peak_to_peak",
                "rate_of_change",
            ],
        )

    @staticmethod
    def _safe(v: Any, default: float = 0.0) -> float:
        if v is None:
            return default
        try:
            f = float(v)
            if np.isnan(f) or np.isinf(f):
                return default
            return f
        except (TypeError, ValueError):
            return default

    def extract(self, values: np.ndarray, timestamps: Optional[np.ndarray] = None) -> TimeDomainFeatures:
        if values is None or len(values) == 0:
            raise BusinessException(
                ErrorCode.INSUFFICIENT_DATA, "特征提取需要非空数据"
            )

        values = np.asarray(values, dtype=np.float64)
        values = np.nan_to_num(values, nan=0.0, posinf=0.0, neginf=0.0)
        n = len(values)

        features = TimeDomainFeatures(sample_count=n)

        v_mean = float(np.mean(values))
        features.mean = v_mean

        v_std = float(np.std(values)) if n > 1 else 0.0
        features.std = v_std
        features.variance = v_std * v_std

        v_max = float(np.max(values))
        v_min = float(np.min(values))
        features.max = v_max
        features.min = v_min
        features.peak_to_peak = v_max - v_min

        features.rms = float(np.sqrt(np.mean(values ** 2)))

        if n >= 5:
            features.p05 = float(np.percentile(values, 5))
            features.p25 = float(np.percentile(values, 25))
            features.p50 = float(np.percentile(values, 50))
            features.p75 = float(np.percentile(values, 75))
            features.p95 = float(np.percentile(values, 95))
            features.iqr = features.p75 - features.p25

        if n >= 3:
            features.skewness = self._safe(stats.skew(values))
            features.kurtosis = self._safe(stats.kurtosis(values))

        if n >= 2:
            if timestamps is not None and len(timestamps) == n:
                dt = np.diff(timestamps)
                dt = np.where(dt <= 0, 1.0, dt)
                rates = np.diff(values) / dt
            else:
                rates = np.diff(values)
            features.rate_of_change_mean = self._safe(np.mean(rates))
            features.rate_of_change_std = self._safe(np.std(rates)) if len(rates) > 1 else 0.0

        if features.rms > 0:
            features.crest_factor = self._safe(v_max / features.rms)
        if v_mean != 0:
            features.waveform_index = self._safe(features.rms / abs(v_mean))
        mean_abs = float(np.mean(np.abs(values)))
        if mean_abs > 0:
            features.impulse_index = self._safe(v_max / mean_abs)
        mean_sqrt_abs = float(np.mean(np.sqrt(np.abs(values)))) ** 2
        if mean_sqrt_abs > 0:
            features.margin_index = self._safe(v_max / mean_sqrt_abs)

        return features

    def extract_windows(
        self,
        values: np.ndarray,
        timestamps: np.ndarray,
        window_seconds: Optional[int] = None,
    ) -> List[TimeDomainFeatures]:
        if len(values) == 0 or len(timestamps) == 0:
            return []

        ws = window_seconds or self.stat_window
        dt = (timestamps[-1] - timestamps[0]) / len(timestamps) if len(timestamps) > 1 else 1.0
        samples_per_window = max(1, int(ws / dt)) if dt > 0 else len(values)

        result: List[TimeDomainFeatures] = []
        for start in range(0, len(values), samples_per_window):
            end = min(start + samples_per_window, len(values))
            if end - start >= 5:
                try:
                    feat = self.extract(values[start:end], timestamps[start:end])
                    result.append(feat)
                except Exception:
                    continue
        return result

    def extract_per_channel(
        self,
        channel_data: Dict[int, np.ndarray],
        timestamps: np.ndarray,
    ) -> Dict[int, TimeDomainFeatures]:
        result: Dict[int, TimeDomainFeatures] = {}
        for cid, vals in channel_data.items():
            try:
                result[cid] = self.extract(vals, timestamps)
            except Exception:
                continue
        return result


feature_extractor = TimeDomainFeatureExtractor()
