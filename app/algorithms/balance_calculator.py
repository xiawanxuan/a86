import math
from typing import List, Optional, Tuple, Dict, Any
from datetime import datetime, timedelta
from dataclasses import dataclass

import numpy as np
from scipy import stats

from app.config.hyperparams import hyperparams
from app.models.error_codes import BusinessException, ErrorCode


@dataclass
class SectionParams:
    gamma: float = 18.0
    k0: float = 0.5
    depth: float = 15.0
    safety_margin: float = 0.05
    min_pressure: float = 50.0
    max_pressure: float = 300.0


class EarthPressureBalanceCalculator:
    def __init__(self):
        ep_cfg = hyperparams.ep_balance
        self._default_params = SectionParams(
            gamma=ep_cfg.get("gamma", 18.0),
            k0=ep_cfg.get("k0", 0.5),
            safety_margin=ep_cfg.get("safety_margin", 0.05),
            min_pressure=ep_cfg.get("min_pressure_kpa", 50.0),
            max_pressure=ep_cfg.get("max_pressure_kpa", 300.0),
        )
        self.dist_cfg = hyperparams.disturbance
        self.overpressure_ratio = self.dist_cfg.get(
            "overpressure_threshold_ratio", 1.25
        )
        self.underpressure_ratio = self.dist_cfg.get(
            "underpressure_threshold_ratio", 0.75
        )

    def _resolve_params(
        self, section_info: Optional[Dict[str, Any]] = None
    ) -> SectionParams:
        if not section_info:
            return self._default_params
        p = self._default_params
        return SectionParams(
            gamma=section_info.get("soil_unit_weight", p.gamma),
            k0=section_info.get("lateral_pressure_coeff", p.k0),
            depth=section_info.get("average_depth", p.depth),
            safety_margin=p.safety_margin,
            min_pressure=p.min_pressure,
            max_pressure=p.max_pressure,
        )

    def calculate_theoretical(
        self,
        chainage: float,
        thrust_speed: Optional[float],
        cutter_torque: Optional[float],
        shield_diameter: float = 6.48,
        section_info: Optional[Dict[str, Any]] = None,
    ) -> float:
        p = self._resolve_params(section_info)

        gamma_h = p.gamma * p.depth
        sigma_v = gamma_h
        P_static = p.k0 * sigma_v

        torque_factor = 0.0
        if cutter_torque is not None and cutter_torque > 0:
            area = math.pi * (shield_diameter / 2) ** 2
            torque_factor = min(0.3, cutter_torque / (shield_diameter * area * 100))

        speed_factor = 0.0
        if thrust_speed is not None and thrust_speed > 0:
            speed_factor = min(0.15, thrust_speed / 500.0)

        P_dynamic = P_static * (1.0 + torque_factor + speed_factor)
        P_eq = P_static + P_dynamic * 0.3

        margin = P_eq * p.safety_margin
        P_eq += margin

        P_eq = max(p.min_pressure, min(p.max_pressure, P_eq))
        return round(P_eq, 3)

    def calculate_theoretical_batch(
        self,
        chainages: np.ndarray,
        thrust_speeds: Optional[np.ndarray],
        cutter_torques: Optional[np.ndarray],
        shield_diameter: float = 6.48,
        section_info: Optional[Dict[str, Any]] = None,
    ) -> np.ndarray:
        n = len(chainages)
        result = np.empty(n, dtype=np.float64)
        for i in range(n):
            ts = float(thrust_speeds[i]) if thrust_speeds is not None and i < len(thrust_speeds) else None
            ct = float(cutter_torques[i]) if cutter_torques is not None and i < len(cutter_torques) else None
            result[i] = self.calculate_theoretical(
                float(chainages[i]), ts, ct, shield_diameter, section_info
            )
        return result

    def compute_deviation(
        self,
        measured_pressures: np.ndarray,
        theoretical_pressures: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        if len(measured_pressures) != len(theoretical_pressures):
            raise BusinessException(
                ErrorCode.BALANCE_CALCULATION_FAILED,
                "实测土压与理论土压数组长度不一致",
            )

        diff = measured_pressures - theoretical_pressures
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(
                theoretical_pressures != 0,
                measured_pressures / theoretical_pressures,
                1.0,
            )
        ratio = np.nan_to_num(ratio, nan=1.0, posinf=10.0, neginf=0.0)
        deviation_ratio = ratio - 1.0

        overpressure = ratio > self.overpressure_ratio
        underpressure = ratio < self.underpressure_ratio

        return deviation_ratio, overpressure, underpressure

    def compute_balance_index(
        self,
        measured_pressures: np.ndarray,
        theoretical_pressures: np.ndarray,
    ) -> float:
        if len(measured_pressures) == 0:
            return 0.0

        _, over, under = self.compute_deviation(
            measured_pressures, theoretical_pressures
        )
        deviation_ratio, _, _ = self.compute_deviation(
            measured_pressures, theoretical_pressures
        )

        total = len(measured_pressures)
        abnormal = np.sum(over) + np.sum(under)
        normal_ratio = max(0.0, 1.0 - abnormal / total)

        abs_dev = np.abs(deviation_ratio)
        mean_abs_dev = float(np.mean(abs_dev)) if len(abs_dev) > 0 else 1.0
        deviation_score = max(0.0, 1.0 - min(1.0, mean_abs_dev))

        cv_pressure = (
            float(np.std(measured_pressures) / np.mean(measured_pressures))
            if np.mean(measured_pressures) != 0
            else 1.0
        )
        stability_score = max(0.0, 1.0 - min(1.0, cv_pressure))

        balance_index = (
            normal_ratio * 0.5 + deviation_score * 0.35 + stability_score * 0.15
        )
        return round(min(1.0, max(0.0, balance_index)), 4)


balance_calculator = EarthPressureBalanceCalculator()
