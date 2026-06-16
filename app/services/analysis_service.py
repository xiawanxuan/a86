import pickle
import asyncio
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime

import numpy as np
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.timescale_conn import AsyncTimescaleSession
from app.db.mysql_conn import get_mysql_session
from app.io.batch_writer import batch_writer
from app.algorithms.balance_calculator import balance_calculator
from app.algorithms.feature_extractor import feature_extractor, TimeDomainFeatures
from app.algorithms.disturbance_detector import disturbance_detector, DisturbanceEvent
from app.models.error_codes import BusinessException, ErrorCode
from app.models.schemas import (
    AnalysisRequest,
    AnalysisResponse,
    DisturbanceEventSchema,
    BalanceAnalysisResultSchema,
)
from app.services.callback_pusher import callback_pusher


class AnalysisService:
    async def _fetch_timescale_data(
        self,
        equipment_id: str,
        tunnel_section_id: str,
        start_time: datetime,
        end_time: datetime,
        channel_ids: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        try:
            async with AsyncTimescaleSession() as session:
                params = {
                    "eq_id": equipment_id,
                    "sec_id": tunnel_section_id,
                    "st": start_time,
                    "et": end_time,
                }

                ep_sql = """
                    SELECT time, chainage, channel_id, channel_name, pressure_kpa,
                           theoretical_kpa, deviation_ratio
                    FROM earth_pressure_ts
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                """
                if channel_ids:
                    placeholders = ", ".join(f":cid{i}" for i in range(len(channel_ids)))
                    ep_sql += f" AND channel_id IN ({placeholders})"
                    for i, cid in enumerate(channel_ids):
                        params[f"cid{i}"] = cid
                ep_sql += " ORDER BY time, channel_id"

                ep_result = await session.execute(text(ep_sql), params)
                ep_rows = ep_result.fetchall()

                tp_sql = """
                    SELECT time, chainage, thrust_speed_mm_min, cutter_torque_knm,
                           total_thrust_kn, screw_speed_rpm
                    FROM tunneling_params_ts
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                    ORDER BY time
                """
                tp_result = await session.execute(text(tp_sql), params)
                tp_rows = tp_result.fetchall()

                return {"earth_pressure": ep_rows, "tunneling_params": tp_rows}
        except Exception as e:
            logger.error(f"时序库取数异常: {e}")
            raise BusinessException(
                ErrorCode.TIMESCALE_CONNECTION_FAILED,
                f"时序库取数失败: {str(e)}",
            ) from e

    async def _fetch_section_info(
        self, tunnel_section_id: str, equipment_id: str
    ) -> Dict[str, Any]:
        try:
            async with get_mysql_session() as session:
                stmt = text(
                    """
                    SELECT t.section_id, t.section_name, t.project_id, t.project_name,
                           t.start_chainage, t.end_chainage, t.soil_type, t.average_depth,
                           t.soil_unit_weight, t.lateral_pressure_coeff,
                           s.diameter, s.earth_pressure_channel_count
                    FROM tunnel_section t
                    LEFT JOIN shield_equipment s ON s.equipment_id = :eq_id
                    WHERE t.section_id = :sec_id
                    LIMIT 1
                    """
                )
                result = await session.execute(
                    stmt, {"sec_id": tunnel_section_id, "eq_id": equipment_id}
                )
                row = result.fetchone()
                if row is None:
                    raise BusinessException(ErrorCode.SECTION_NOT_FOUND)
                return dict(row._mapping)
        except BusinessException:
            raise
        except Exception as e:
            logger.error(f"取标段信息失败: {e}")
            raise BusinessException(
                ErrorCode.MYSQL_CONNECTION_FAILED, f"取标段信息失败: {str(e)}"
            ) from e

    @staticmethod
    def _timedelta_seconds(td) -> float:
        try:
            return td.total_seconds()
        except AttributeError:
            return float(td / np.timedelta64(1, "s"))

    @staticmethod
    def _organize_ep_by_channel(
        rows: List[Any],
    ) -> Tuple[Dict[int, np.ndarray], Dict[int, np.ndarray], Dict[int, np.ndarray], Dict[int, np.ndarray], Dict[int, np.ndarray]]:
        if not rows:
            return {}, {}, {}, {}, {}

        channel_map: Dict[int, List[float]] = {}
        time_map: Dict[int, List[datetime]] = {}
        chainage_map: Dict[int, List[float]] = {}
        theory_map: Dict[int, List[float]] = {}

        for r in rows:
            cid = int(r.channel_id)
            channel_map.setdefault(cid, []).append(float(r.pressure_kpa))
            time_map.setdefault(cid, []).append(r.time)
            chainage_map.setdefault(cid, []).append(float(r.chainage))
            theory_map.setdefault(cid, []).append(
                float(r.theoretical_kpa) if r.theoretical_kpa is not None else 0.0
            )

        pressures_arr: Dict[int, np.ndarray] = {}
        theories_arr: Dict[int, np.ndarray] = {}
        deviations_arr: Dict[int, np.ndarray] = {}
        times_arr: Dict[int, np.ndarray] = {}
        chainages_arr: Dict[int, np.ndarray] = {}

        for cid in sorted(channel_map.keys()):
            p = np.array(channel_map[cid])
            pressures_arr[cid] = p
            t = np.array(theory_map[cid])
            theories_arr[cid] = t
            times_arr[cid] = np.array(time_map[cid])
            chainages_arr[cid] = np.array(chainage_map[cid])
            with np.errstate(divide="ignore", invalid="ignore"):
                d = np.where(t != 0, (p - t) / t, 0.0)
            d = np.nan_to_num(d, nan=0.0)
            deviations_arr[cid] = d

        return pressures_arr, theories_arr, deviations_arr, times_arr, chainages_arr

    @staticmethod
    def _interpolate_tunneling_params(
        tp_rows: List[Any], target_times: np.ndarray
    ) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        if not tp_rows or len(target_times) == 0:
            return None, None

        tp_times = np.array([r.time for r in tp_rows])
        speeds = np.array(
            [
                float(r.thrust_speed_mm_min) if r.thrust_speed_mm_min is not None else 0.0
                for r in tp_rows
            ]
        )
        torques = np.array(
            [
                float(r.cutter_torque_knm) if r.cutter_torque_knm is not None else 0.0
                for r in tp_rows
            ]
        )

        if len(tp_times) < 2:
            out_speed = np.full(len(target_times), speeds[0] if speeds else 0.0)
            out_torque = np.full(len(target_times), torques[0] if torques else 0.0)
            return out_speed, out_torque

        def interp(ts: np.ndarray, vs: np.ndarray, tt: np.ndarray) -> np.ndarray:
            tt_f = np.array([t.timestamp() for t in tt])
            ts_f = np.array([t.timestamp() for t in ts])
            return np.interp(tt_f, ts_f, vs)

        return interp(tp_times, speeds, target_times), interp(tp_times, torques, target_times)

    async def _save_failed_raw(
        self,
        equipment_id: str,
        tunnel_section_id: str,
        start_time: datetime,
        end_time: datetime,
        ep_rows: List[Any],
        tp_rows: List[Any],
        error_message: str,
    ) -> str:
        try:
            blob = pickle.dumps({"earth_pressure": ep_rows, "tunneling_params": tp_rows})
            failure_id = await batch_writer.save_failed_raw_data(
                equipment_id=equipment_id,
                tunnel_section_id=tunnel_section_id,
                data_type="FULL_ANALYSIS_BUNDLE",
                start_time=start_time,
                end_time=end_time,
                raw_blob=blob,
                record_count=len(ep_rows) + len(tp_rows),
                error_message=error_message,
                error_code=str(ErrorCode.ANALYSIS_FAILED.value),
            )
            return f"FAIL_{failure_id}"
        except Exception as e:
            logger.error(f"留存原始数据失败: {e}")
            return "SAVE_FAILED"

    async def run_analysis(self, req: AnalysisRequest) -> AnalysisResponse:
        section_info = await self._fetch_section_info(req.tunnel_section_id, req.equipment_id)

        data = await self._fetch_timescale_data(
            req.equipment_id,
            req.tunnel_section_id,
            req.start_time,
            req.end_time,
            req.channel_ids,
        )
        ep_rows = data["earth_pressure"]
        tp_rows = data["tunneling_params"]

        total_records = len(ep_rows)
        if total_records < 30:
            error_msg = f"数据量不足，仅{total_records}条土压记录，至少需要30条"
            raw_saved = False
            raw_ref = None
            if req.save_failed_raw:
                raw_ref = await self._save_failed_raw(
                    req.equipment_id,
                    req.tunnel_section_id,
                    req.start_time,
                    req.end_time,
                    ep_rows,
                    tp_rows,
                    error_msg,
                )
                raw_saved = True
            raise BusinessException(
                ErrorCode.RAW_DATA_SAVED if raw_saved else ErrorCode.INSUFFICIENT_DATA,
                error_msg,
                {"raw_data_saved": raw_saved, "raw_data_ref": raw_ref},
            )

        try:
            (
                pressures_by_channel,
                theories_by_channel,
                deviations_by_channel,
                times_by_channel,
                chainages_by_channel,
            ) = self._organize_ep_by_channel(ep_rows)

            thrust_speeds_by_channel: Dict[int, Optional[np.ndarray]] = {}
            cutter_torques_by_channel: Dict[int, Optional[np.ndarray]] = {}
            for cid, ch_times in times_by_channel.items():
                speeds, torques = self._interpolate_tunneling_params(
                    tp_rows, ch_times
                )
                thrust_speeds_by_channel[cid] = speeds
                cutter_torques_by_channel[cid] = torques

            detection_result = disturbance_detector.detect_all_channels(
                times_by_channel,
                chainages_by_channel,
                pressures_by_channel,
                section_info,
                thrust_speeds_by_channel,
                cutter_torques_by_channel,
            )
            all_events: List[DisturbanceEvent] = detection_result["events"]

            disturbance_schemas = [
                DisturbanceEventSchema(
                    equipment_id=req.equipment_id,
                    tunnel_section_id=req.tunnel_section_id,
                    disturbance_type=e.disturbance_type,
                    start_time=e.start_time,
                    end_time=e.end_time,
                    start_chainage=e.start_chainage,
                    end_chainage=e.end_chainage,
                    channel_id=e.channel_id,
                    max_pressure_kpa=(
                        float(np.max(e.pressures)) if len(e.pressures) else None
                    ),
                    min_pressure_kpa=(
                        float(np.min(e.pressures)) if len(e.pressures) else None
                    ),
                    avg_pressure_kpa=(
                        float(np.mean(e.pressures)) if len(e.pressures) else None
                    ),
                    avg_theoretical_kpa=(
                        float(np.mean(e.theoreticals))
                        if e.theoreticals is not None and len(e.theoreticals)
                        else None
                    ),
                    max_deviation_ratio=e.max_deviation,
                    severity_score=e.severity_score,
                    duration_seconds=(e.end_time - e.start_time).total_seconds(),
                    raw_pressures=(
                        [float(p) for p in e.pressures] if len(e.pressures) else None
                    ),
                    raw_timestamps=(
                        [e.start_time]  # use start/end if no timestamps
                        if not hasattr(e, "timestamps") or e.timestamps is None or len(e.timestamps) == 0
                        else [
                            (
                                datetime.fromisoformat(t.isoformat())
                                if hasattr(t, "isoformat")
                                else t
                            )
                            for t in e.timestamps
                        ]
                    ),
                    raw_theoreticals=(
                        None
                        if e.theoreticals is None or len(e.theoreticals) == 0
                        else [float(t) for t in e.theoreticals]
                    ),
                )
                for e in all_events
            ]

            event_db_dicts = [
                e.to_db_dict(req.equipment_id, req.tunnel_section_id)
                for e in all_events
            ]
            if event_db_dicts:
                await batch_writer.save_disturbance_events(event_db_dicts)

            balance_results: List[BalanceAnalysisResultSchema] = []
            balance_db_dicts: List[Dict[str, Any]] = []

            window_seconds = 60

            for cid in sorted(pressures_by_channel.keys()):
                pressures = pressures_by_channel[cid]
                theories = theories_by_channel.get(cid)
                ch_times = times_by_channel[cid]
                ch_chainages = chainages_by_channel[cid]
                ch_speeds = thrust_speeds_by_channel.get(cid)
                ch_torques = cutter_torques_by_channel.get(cid)
                n = len(pressures)

                if n < 2:
                    continue

                dt = (
                    self._timedelta_seconds(ch_times[-1] - ch_times[0]) / n
                    if n > 1
                    else 1.0
                )
                samples_per_window = max(10, int(window_seconds / max(dt, 0.001)))

                for start in range(0, n, samples_per_window):
                    end = min(start + samples_per_window, n)
                    if end - start < 10:
                        continue

                    seg_p = pressures[start:end]
                    seg_t = theories[start:end] if theories is not None else None
                    seg_times = ch_times[start:end]
                    seg_ch = ch_chainages[start:end]

                    if seg_t is None or np.count_nonzero(seg_t) == 0:
                        seg_t = balance_calculator.calculate_theoretical_batch(
                            seg_ch,
                            (
                                ch_speeds[start:end]
                                if ch_speeds is not None
                                else None
                            ),
                            (
                                ch_torques[start:end]
                                if ch_torques is not None
                                else None
                            ),
                            section_info=section_info,
                        )

                    dev_ratio, over, under = balance_calculator.compute_deviation(
                        seg_p, seg_t
                    )
                    bidx = balance_calculator.compute_balance_index(seg_p, seg_t)

                    try:
                        fv = feature_extractor.extract(seg_p, seg_times)
                        fv_dict = fv.to_dict()
                    except Exception:
                        fv_dict = {}

                    schema = BalanceAnalysisResultSchema(
                        equipment_id=req.equipment_id,
                        tunnel_section_id=req.tunnel_section_id,
                        window_start=seg_times[0],
                        window_end=seg_times[-1],
                        start_chainage=(
                            float(seg_ch[0]) if seg_ch is not None else None
                        ),
                        end_chainage=(
                            float(seg_ch[-1]) if seg_ch is not None else None
                        ),
                        channel_id=cid,
                        mean_pressure_kpa=float(np.mean(seg_p)),
                        std_pressure_kpa=float(np.std(seg_p)) if len(seg_p) > 1 else 0.0,
                        mean_theoretical_kpa=float(np.mean(seg_t)),
                        mean_deviation_ratio=float(np.mean(dev_ratio)),
                        overpressure_count=int(np.sum(over)),
                        underpressure_count=int(np.sum(under)),
                        balance_index=bidx,
                        feature_vector=fv_dict,
                    )
                    balance_results.append(schema)
                    balance_db_dicts.append(
                        {
                            "eq": req.equipment_id,
                            "sec": req.tunnel_section_id,
                            "wst": seg_times[0],
                            "wet": seg_times[-1],
                            "schg": (
                                float(seg_ch[0]) if seg_ch is not None else None
                            ),
                            "echg": (
                                float(seg_ch[-1]) if seg_ch is not None else None
                            ),
                            "cid": cid,
                            "pmean": float(np.mean(seg_p)),
                            "pstd": (
                                float(np.std(seg_p)) if len(seg_p) > 1 else 0.0
                            ),
                            "tmean": float(np.mean(seg_t)),
                            "dmean": float(np.mean(dev_ratio)),
                            "ocnt": int(np.sum(over)),
                            "ucnt": int(np.sum(under)),
                            "bidx": bidx,
                            "fvec": fv_dict,
                            "status": "COMPLETED",
                            "emsg": None,
                        }
                    )

            if balance_db_dicts:
                await batch_writer.save_balance_analysis(balance_db_dicts)

            if disturbance_schemas and callback_pusher.enabled:
                async def _fire_callbacks():
                    for event_schema in disturbance_schemas:
                        try:
                            await callback_pusher.enqueue_alert(
                                event=event_schema,
                                balance_results=balance_results,
                                equipment_id=req.equipment_id,
                                tunnel_section_id=req.tunnel_section_id,
                            )
                        except Exception as e:
                            logger.error(f"入队回调告警失败: {e}")

                asyncio.create_task(_fire_callbacks())

            return AnalysisResponse(
                equipment_id=req.equipment_id,
                tunnel_section_id=req.tunnel_section_id,
                analysis_start=req.start_time,
                analysis_end=req.end_time,
                status="COMPLETED",
                disturbance_events=disturbance_schemas,
                balance_results=balance_results,
                analyzed_records=total_records,
                processed_channels=len(pressures_by_channel),
                error_message=None,
                raw_data_saved=False,
                raw_data_ref=None,
            )

        except BusinessException:
            raise
        except Exception as e:
            logger.exception(f"分析异常: {e}")
            error_msg = f"分析过程异常: {str(e)}"
            raw_saved = False
            raw_ref = None
            if req.save_failed_raw:
                raw_ref = await self._save_failed_raw(
                    req.equipment_id,
                    req.tunnel_section_id,
                    req.start_time,
                    req.end_time,
                    ep_rows,
                    tp_rows,
                    error_msg,
                )
                raw_saved = True
            raise BusinessException(
                ErrorCode.RAW_DATA_SAVED if raw_saved else ErrorCode.ANALYSIS_FAILED,
                error_msg,
                {"raw_data_saved": raw_saved, "raw_data_ref": raw_ref},
            ) from e


analysis_service = AnalysisService()
