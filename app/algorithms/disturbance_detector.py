from typing import List, Optional, Dict, Any, Tuple
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from app.config.hyperparams import hyperparams
from app.models.error_codes import BusinessException, ErrorCode
from app.algorithms.balance_calculator import balance_calculator
from app.algorithms.feature_extractor import feature_extractor, TimeDomainFeatures


@dataclass
class DisturbanceEvent:
    disturbance_type: str
    start_idx: int
    end_idx: int
    start_time: datetime
    end_time: datetime
    start_chainage: Optional[float]
    end_chainage: Optional[float]
    channel_id: int
    pressures: np.ndarray
    theoreticals: Optional[np.ndarray]
    deviation_ratios: np.ndarray
    features: Optional[TimeDomainFeatures] = None
    severity_score: float = 0.0
    max_deviation: float = 0.0

    def to_db_dict(
        self, equipment_id: str, tunnel_section_id: str, raw_data_ref: Optional[str] = None
    ) -> Dict[str, Any]:
        return {
            "eq": equipment_id,
            "sec": tunnel_section_id,
            "dtype": self.disturbance_type,
            "st": self.start_time,
            "et": self.end_time,
            "schg": self.start_chainage,
            "echg": self.end_chainage,
            "cid": self.channel_id,
            "pmax": float(np.max(self.pressures)) if len(self.pressures) else None,
            "pmin": float(np.min(self.pressures)) if len(self.pressures) else None,
            "pavg": float(np.mean(self.pressures)) if len(self.pressures) else None,
            "tavg": (
                float(np.mean(self.theoreticals))
                if self.theoreticals is not None and len(self.theoreticals)
                else None
            ),
            "dmax": float(np.max(np.abs(self.deviation_ratios)))
            if len(self.deviation_ratios)
            else None,
            "sev": round(self.severity_score, 4),
            "dur": self._to_seconds(self.end_time - self.start_time),
            "ref": raw_data_ref,
            "status": "COMPLETED",
            "emsg": None,
        }


class DisturbanceDetector:
    def __init__(self):
        dist_cfg = hyperparams.disturbance
        self.overpressure_ratio = dist_cfg.get("overpressure_threshold_ratio", 1.25)
        self.underpressure_ratio = dist_cfg.get(
            "underpressure_threshold_ratio", 0.75
        )
        self.min_duration = dist_cfg.get("min_duration_seconds", 5.0)
        self.max_gap = dist_cfg.get("max_gap_seconds", 3.0)
        self.window_size = dist_cfg.get("window_size_seconds", 10.0)
        self.moving_avg_window = dist_cfg.get("moving_average_window", 30)

    @staticmethod
    def _to_seconds(td) -> float:
        try:
            return td.total_seconds()
        except AttributeError:
            return float(td / np.timedelta64(1, "s"))

    @staticmethod
    def _moving_average(arr: np.ndarray, window: int) -> np.ndarray:
        if len(arr) < window:
            return np.copy(arr)
        kernel = np.ones(window) / window
        return np.convolve(arr, kernel, mode="same")

    def _find_events(
        self,
        flag_arr: np.ndarray,
        timestamps: np.ndarray,
        chainages: Optional[np.ndarray],
        disturbance_type: str,
        channel_id: int,
        pressures: np.ndarray,
        theoreticals: Optional[np.ndarray],
        deviation_ratios: np.ndarray,
    ) -> List[DisturbanceEvent]:
        events: List[DisturbanceEvent] = []
        n = len(flag_arr)
        if n == 0:
            return events

        i = 0
        while i < n:
            if flag_arr[i]:
                start_idx = i
                while i < n and (
                    flag_arr[i]
                    or (
                        i + 1 < n
                        and self._to_seconds(timestamps[i + 1] - timestamps[i]) <= self.max_gap
                    )
                ):
                    i += 1
                    if i >= n:
                        break
                end_idx = i - 1

                if end_idx > start_idx:
                    duration = self._to_seconds(timestamps[end_idx] - timestamps[start_idx])
                    if duration >= self.min_duration:
                        seg_press = pressures[start_idx : end_idx + 1]
                        seg_dev = deviation_ratios[start_idx : end_idx + 1]
                        seg_theory = (
                            theoreticals[start_idx : end_idx + 1]
                            if theoreticals is not None
                            else None
                        )

                        features = None
                        try:
                            features = feature_extractor.extract(seg_press)
                        except Exception:
                            pass

                        severity = self._compute_severity(seg_press, seg_dev, duration, features)
                        max_dev = float(np.max(np.abs(seg_dev))) if len(seg_dev) else 0.0

                        event = DisturbanceEvent(
                            disturbance_type=disturbance_type,
                            start_idx=start_idx,
                            end_idx=end_idx,
                            start_time=timestamps[start_idx],
                            end_time=timestamps[end_idx],
                            start_chainage=(
                                float(chainages[start_idx])
                                if chainages is not None
                                else None
                            ),
                            end_chainage=(
                                float(chainages[end_idx])
                                if chainages is not None
                                else None
                            ),
                            channel_id=channel_id,
                            pressures=seg_press,
                            theoreticals=seg_theory,
                            deviation_ratios=seg_dev,
                            features=features,
                            severity_score=severity,
                            max_deviation=max_dev,
                        )
                        events.append(event)
            else:
                i += 1
        return events

    def _compute_severity(
        self,
        pressures: np.ndarray,
        deviations: np.ndarray,
        duration: float,
        features: Optional[TimeDomainFeatures],
    ) -> float:
        if len(pressures) == 0:
            return 0.0

        abs_dev = np.abs(deviations)
        mean_dev = float(np.mean(abs_dev))
        max_dev = float(np.max(abs_dev))

        dev_score = min(1.0, mean_dev / 0.5)
        peak_score = min(1.0, max_dev / 1.0)
        dur_score = min(1.0, duration / 60.0)

        std_score = 0.0
        if features is not None:
            mean_p = features.mean or 1.0
            if mean_p > 0:
                std_score = min(1.0, features.std / (mean_p * 0.3))

        severity = (
            dev_score * 0.35 + peak_score * 0.3 + dur_score * 0.25 + std_score * 0.1
        )
        return round(min(1.0, max(0.0, severity)), 4)

    def detect_channel(
        self,
        timestamps: np.ndarray,
        chainages: Optional[np.ndarray],
        measured_pressures: np.ndarray,
        channel_id: int,
        section_info: Optional[Dict[str, Any]] = None,
        thrust_speeds: Optional[np.ndarray] = None,
        cutter_torques: Optional[np.ndarray] = None,
    ) -> Tuple[List[DisturbanceEvent], np.ndarray, np.ndarray]:
        if len(measured_pressures) < 10:
            raise BusinessException(
                ErrorCode.INSUFFICIENT_DATA,
                f"通道{channel_id}数据不足，至少需要10个样本",
            )

        smoothed = self._moving_average(measured_pressures, self.moving_avg_window)

        theoreticals = balance_calculator.calculate_theoretical_batch(
            chainages if chainages is not None else np.zeros(len(timestamps)),
            thrust_speeds,
            cutter_torques,
            section_info=section_info,
        )

        _, overpressure, underpressure = balance_calculator.compute_deviation(
            smoothed, theoreticals
        )
        deviation_ratio, _, _ = balance_calculator.compute_deviation(
            smoothed, theoreticals
        )

        events: List[DisturbanceEvent] = []

        over_events = self._find_events(
            overpressure,
            timestamps,
            chainages,
            "OVERPRESSURE",
            channel_id,
            smoothed,
            theoreticals,
            deviation_ratio,
        )
        events.extend(over_events)

        under_events = self._find_events(
            underpressure,
            timestamps,
            chainages,
            "UNDERPRESSURE",
            channel_id,
            smoothed,
            theoreticals,
            deviation_ratio,
        )
        events.extend(under_events)

        return events, theoreticals, deviation_ratio

    def detect_all_channels(
        self,
        timestamps_by_channel: Dict[int, np.ndarray],
        chainages_by_channel: Dict[int, np.ndarray],
        channel_pressures: Dict[int, np.ndarray],
        section_info: Optional[Dict[str, Any]] = None,
        thrust_speeds_by_channel: Optional[Dict[int, np.ndarray]] = None,
        cutter_torques_by_channel: Optional[Dict[int, np.ndarray]] = None,
    ) -> Dict[str, Any]:
        all_events: List[DisturbanceEvent] = []
        channel_theoreticals: Dict[int, np.ndarray] = {}
        channel_deviations: Dict[int, np.ndarray] = {}

        for cid, pressures in channel_pressures.items():
            try:
                ch_timestamps = timestamps_by_channel.get(cid)
                ch_chainages = chainages_by_channel.get(cid)
                ch_speeds = (
                    thrust_speeds_by_channel.get(cid)
                    if thrust_speeds_by_channel
                    else None
                )
                ch_torques = (
                    cutter_torques_by_channel.get(cid)
                    if cutter_torques_by_channel
                    else None
                )

                if ch_timestamps is None or len(ch_timestamps) != len(pressures):
                    continue

                events, theory, dev = self.detect_channel(
                    ch_timestamps,
                    ch_chainages,
                    pressures,
                    cid,
                    section_info,
                    ch_speeds,
                    ch_torques,
                )
                all_events.extend(events)
                channel_theoreticals[cid] = theory
                channel_deviations[cid] = dev
            except BusinessException:
                continue
            except Exception as e:
                raise BusinessException(
                    ErrorCode.DISTURBANCE_DETECTION_FAILED,
                    f"通道{cid}扰动识别异常: {str(e)}",
                ) from e

        all_events.sort(key=lambda e: e.start_time)

        return {
            "events": all_events,
            "channel_theoreticals": channel_theoreticals,
            "channel_deviations": channel_deviations,
        }


disturbance_detector = DisturbanceDetector()
