from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime

import numpy as np
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.timescale_conn import AsyncTimescaleSession
from app.db.mysql_conn import get_mysql_session
from app.models.error_codes import BusinessException, ErrorCode
from app.models.schemas import (
    QueryRequest,
    DisturbanceQueryRequest,
    EarthPressureQueryItem,
    PaginatedResponse,
    DisturbanceEventSchema,
    BalanceAnalysisResultSchema,
    SectionInfoSchema,
    EquipmentInfoSchema,
    StatsSummarySchema,
)


class QueryService:
    async def query_earth_pressure(
        self, req: QueryRequest
    ) -> PaginatedResponse:
        offset = (req.page - 1) * req.page_size
        params: Dict[str, Any] = {}
        conditions: List[str] = []

        if req.tunnel_section_id:
            conditions.append("tunnel_section_id = :sec_id")
            params["sec_id"] = req.tunnel_section_id
        if req.equipment_id:
            conditions.append("equipment_id = :eq_id")
            params["eq_id"] = req.equipment_id
        if req.start_chainage is not None:
            conditions.append("chainage >= :schg")
            params["schg"] = req.start_chainage
        if req.end_chainage is not None:
            conditions.append("chainage <= :echg")
            params["echg"] = req.end_chainage
        if req.start_time:
            conditions.append("time >= :st")
            params["st"] = req.start_time
        if req.end_time:
            conditions.append("time <= :et")
            params["et"] = req.end_time
        if req.channel_ids:
            placeholders = ", ".join(f":cid{i}" for i in range(len(req.channel_ids)))
            conditions.append(f"channel_id IN ({placeholders})")
            for i, cid in enumerate(req.channel_ids):
                params[f"cid{i}"] = cid

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""

        count_sql = f"SELECT COUNT(*) FROM earth_pressure_ts{where_clause}"
        data_sql = f"""
            SELECT time, chainage, channel_id, channel_name,
                   pressure_kpa, theoretical_kpa, deviation_ratio
            FROM earth_pressure_ts
            {where_clause}
            ORDER BY time, channel_id
            LIMIT :limit OFFSET :offset
        """
        params["limit"] = req.page_size
        params["offset"] = offset

        try:
            async with AsyncTimescaleSession() as session:
                count_result = await session.execute(text(count_sql), params)
                total = int(count_result.scalar() or 0)

                data_result = await session.execute(text(data_sql), params)
                rows = data_result.fetchall()

                items = [
                    EarthPressureQueryItem(
                        time=r.time,
                        chainage=float(r.chainage),
                        channel_id=int(r.channel_id),
                        channel_name=r.channel_name,
                        pressure_kpa=float(r.pressure_kpa),
                        theoretical_kpa=(
                            float(r.theoretical_kpa)
                            if r.theoretical_kpa is not None
                            else None
                        ),
                        deviation_ratio=(
                            float(r.deviation_ratio)
                            if r.deviation_ratio is not None
                            else None
                        ),
                    )
                    for r in rows
                ]

                return PaginatedResponse(
                    items=items,
                    total=total,
                    page=req.page,
                    page_size=req.page_size,
                    has_more=(offset + len(items)) < total,
                )
        except Exception as e:
            logger.error(f"查询土压数据失败: {e}")
            raise BusinessException(
                ErrorCode.TIMESCALE_CONNECTION_FAILED,
                f"查询土压数据失败: {str(e)}",
            ) from e

    async def query_disturbances(
        self, req: DisturbanceQueryRequest
    ) -> PaginatedResponse:
        offset = (req.page - 1) * req.page_size
        params: Dict[str, Any] = {}
        conditions: List[str] = []

        if req.tunnel_section_id:
            conditions.append("tunnel_section_id = :sec_id")
            params["sec_id"] = req.tunnel_section_id
        if req.equipment_id:
            conditions.append("equipment_id = :eq_id")
            params["eq_id"] = req.equipment_id
        if req.start_time:
            conditions.append("start_time >= :st")
            params["st"] = req.start_time
        if req.end_time:
            conditions.append("start_time <= :et")
            params["et"] = req.end_time
        if req.disturbance_type:
            conditions.append("disturbance_type = :dtype")
            params["dtype"] = req.disturbance_type
        if req.min_severity is not None:
            conditions.append("severity_score >= :minsev")
            params["minsev"] = req.min_severity

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""

        count_sql = f"SELECT COUNT(*) FROM disturbance_events{where_clause}"
        data_sql = f"""
            SELECT event_id, equipment_id, tunnel_section_id, disturbance_type,
                   start_time, end_time, start_chainage, end_chainage,
                   channel_id, max_pressure_kpa, min_pressure_kpa,
                   avg_pressure_kpa, avg_theoretical_kpa, max_deviation_ratio,
                   severity_score, duration_seconds
            FROM disturbance_events
            {where_clause}
            ORDER BY start_time DESC
            LIMIT :limit OFFSET :offset
        """
        params["limit"] = req.page_size
        params["offset"] = offset

        try:
            async with AsyncTimescaleSession() as session:
                count_result = await session.execute(text(count_sql), params)
                total = int(count_result.scalar() or 0)

                data_result = await session.execute(text(data_sql), params)
                rows = data_result.fetchall()

                items = [
                    DisturbanceEventSchema(
                        event_id=int(r.event_id),
                        equipment_id=r.equipment_id,
                        tunnel_section_id=r.tunnel_section_id,
                        disturbance_type=r.disturbance_type,
                        start_time=r.start_time,
                        end_time=r.end_time,
                        start_chainage=(
                            float(r.start_chainage)
                            if r.start_chainage is not None
                            else None
                        ),
                        end_chainage=(
                            float(r.end_chainage)
                            if r.end_chainage is not None
                            else None
                        ),
                        channel_id=(
                            int(r.channel_id) if r.channel_id is not None else None
                        ),
                        max_pressure_kpa=(
                            float(r.max_pressure_kpa)
                            if r.max_pressure_kpa is not None
                            else None
                        ),
                        min_pressure_kpa=(
                            float(r.min_pressure_kpa)
                            if r.min_pressure_kpa is not None
                            else None
                        ),
                        avg_pressure_kpa=(
                            float(r.avg_pressure_kpa)
                            if r.avg_pressure_kpa is not None
                            else None
                        ),
                        avg_theoretical_kpa=(
                            float(r.avg_theoretical_kpa)
                            if r.avg_theoretical_kpa is not None
                            else None
                        ),
                        max_deviation_ratio=(
                            float(r.max_deviation_ratio)
                            if r.max_deviation_ratio is not None
                            else None
                        ),
                        severity_score=(
                            float(r.severity_score)
                            if r.severity_score is not None
                            else None
                        ),
                        duration_seconds=(
                            float(r.duration_seconds)
                            if r.duration_seconds is not None
                            else None
                        ),
                    )
                    for r in rows
                ]

                return PaginatedResponse(
                    items=items,
                    total=total,
                    page=req.page,
                    page_size=req.page_size,
                    has_more=(offset + len(items)) < total,
                )
        except Exception as e:
            logger.error(f"查询扰动事件失败: {e}")
            raise BusinessException(
                ErrorCode.TIMESCALE_CONNECTION_FAILED,
                f"查询扰动事件失败: {str(e)}",
            ) from e

    async def query_balance_analysis(
        self,
        tunnel_section_id: Optional[str] = None,
        equipment_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        channel_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 100,
    ) -> PaginatedResponse:
        offset = (page - 1) * page_size
        params: Dict[str, Any] = {}
        conditions: List[str] = []

        if tunnel_section_id:
            conditions.append("tunnel_section_id = :sec_id")
            params["sec_id"] = tunnel_section_id
        if equipment_id:
            conditions.append("equipment_id = :eq_id")
            params["eq_id"] = equipment_id
        if start_time:
            conditions.append("window_start >= :st")
            params["st"] = start_time
        if end_time:
            conditions.append("window_end <= :et")
            params["et"] = end_time
        if channel_id is not None:
            conditions.append("channel_id = :cid")
            params["cid"] = channel_id

        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""

        count_sql = f"SELECT COUNT(*) FROM balance_analysis_results{where_clause}"
        data_sql = f"""
            SELECT analysis_id, equipment_id, tunnel_section_id,
                   window_start, window_end, start_chainage, end_chainage,
                   channel_id, mean_pressure_kpa, std_pressure_kpa,
                   mean_theoretical_kpa, mean_deviation_ratio,
                   overpressure_count, underpressure_count, balance_index,
                   feature_vector
            FROM balance_analysis_results
            {where_clause}
            ORDER BY window_start DESC
            LIMIT :limit OFFSET :offset
        """
        params["limit"] = page_size
        params["offset"] = offset

        try:
            async with AsyncTimescaleSession() as session:
                count_result = await session.execute(text(count_sql), params)
                total = int(count_result.scalar() or 0)

                data_result = await session.execute(text(data_sql), params)
                rows = data_result.fetchall()

                items = [
                    BalanceAnalysisResultSchema(
                        analysis_id=int(r.analysis_id),
                        equipment_id=r.equipment_id,
                        tunnel_section_id=r.tunnel_section_id,
                        window_start=r.window_start,
                        window_end=r.window_end,
                        start_chainage=(
                            float(r.start_chainage)
                            if r.start_chainage is not None
                            else None
                        ),
                        end_chainage=(
                            float(r.end_chainage)
                            if r.end_chainage is not None
                            else None
                        ),
                        channel_id=int(r.channel_id),
                        mean_pressure_kpa=float(r.mean_pressure_kpa) if r.mean_pressure_kpa is not None else None,
                        std_pressure_kpa=float(r.std_pressure_kpa) if r.std_pressure_kpa is not None else None,
                        mean_theoretical_kpa=float(r.mean_theoretical_kpa) if r.mean_theoretical_kpa is not None else None,
                        mean_deviation_ratio=float(r.mean_deviation_ratio) if r.mean_deviation_ratio is not None else None,
                        overpressure_count=int(r.overpressure_count or 0),
                        underpressure_count=int(r.underpressure_count or 0),
                        balance_index=float(r.balance_index) if r.balance_index is not None else None,
                        feature_vector=(
                            dict(r.feature_vector) if r.feature_vector else None
                        ),
                    )
                    for r in rows
                ]

                return PaginatedResponse(
                    items=items,
                    total=total,
                    page=page,
                    page_size=page_size,
                    has_more=(offset + len(items)) < total,
                )
        except Exception as e:
            logger.error(f"查询平衡分析结果失败: {e}")
            raise BusinessException(
                ErrorCode.TIMESCALE_CONNECTION_FAILED,
                f"查询平衡分析结果失败: {str(e)}",
            ) from e

    async def list_sections(
        self, status: Optional[str] = None
    ) -> List[SectionInfoSchema]:
        try:
            async with get_mysql_session() as session:
                sql = """
                    SELECT section_id, section_name, project_id, project_name,
                           start_chainage, end_chainage, soil_type, average_depth,
                           soil_unit_weight, lateral_pressure_coeff
                    FROM tunnel_section
                """
                params = {}
                if status:
                    sql += " WHERE status = :status"
                    params["status"] = status
                sql += " ORDER BY project_id, section_id"

                result = await session.execute(text(sql), params)
                rows = result.fetchall()

                return [
                    SectionInfoSchema(
                        section_id=r.section_id,
                        section_name=r.section_name,
                        project_id=r.project_id,
                        project_name=r.project_name,
                        start_chainage=float(r.start_chainage),
                        end_chainage=float(r.end_chainage),
                        soil_type=r.soil_type,
                        average_depth=(
                            float(r.average_depth) if r.average_depth else None
                        ),
                        soil_unit_weight=(
                            float(r.soil_unit_weight) if r.soil_unit_weight else None
                        ),
                        lateral_pressure_coeff=(
                            float(r.lateral_pressure_coeff)
                            if r.lateral_pressure_coeff
                            else None
                        ),
                    )
                    for r in rows
                ]
        except Exception as e:
            logger.error(f"查询标段列表失败: {e}")
            raise BusinessException(
                ErrorCode.MYSQL_CONNECTION_FAILED,
                f"查询标段列表失败: {str(e)}",
            ) from e

    async def list_equipments(
        self, status: Optional[str] = None, section_id: Optional[str] = None
    ) -> List[EquipmentInfoSchema]:
        try:
            async with get_mysql_session() as session:
                sql = """
                    SELECT equipment_id, equipment_name, equipment_model,
                           diameter, current_section_id, status,
                           earth_pressure_channel_count
                    FROM shield_equipment
                """
                params = {}
                conditions = []
                if status:
                    conditions.append("status = :status")
                    params["status"] = status
                if section_id:
                    conditions.append("current_section_id = :sec")
                    params["sec"] = section_id
                if conditions:
                    sql += " WHERE " + " AND ".join(conditions)
                sql += " ORDER BY equipment_id"

                result = await session.execute(text(sql), params)
                rows = result.fetchall()

                return [
                    EquipmentInfoSchema(
                        equipment_id=r.equipment_id,
                        equipment_name=r.equipment_name,
                        equipment_model=r.equipment_model,
                        diameter=float(r.diameter),
                        current_section_id=r.current_section_id,
                        status=r.status,
                        earth_pressure_channel_count=int(r.earth_pressure_channel_count),
                    )
                    for r in rows
                ]
        except Exception as e:
            logger.error(f"查询设备列表失败: {e}")
            raise BusinessException(
                ErrorCode.MYSQL_CONNECTION_FAILED,
                f"查询设备列表失败: {str(e)}",
            ) from e

    async def get_stats_summary(
        self,
        equipment_id: str,
        tunnel_section_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> StatsSummarySchema:
        try:
            async with AsyncTimescaleSession() as session:
                params = {
                    "eq_id": equipment_id,
                    "sec_id": tunnel_section_id,
                    "st": start_time,
                    "et": end_time,
                }

                ep_summary_sql = """
                    SELECT COUNT(*) as total,
                           MIN(time) as tmin, MAX(time) as tmax,
                           MIN(chainage) as cmin, MAX(chainage) as cmax
                    FROM earth_pressure_ts
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                """
                ep_result = await session.execute(text(ep_summary_sql), params)
                ep_row = ep_result.fetchone()
                total_records = int(ep_row.total or 0)
                ts_min = ep_row.tmin or start_time
                ts_max = ep_row.tmax or end_time
                ch_min = float(ep_row.cmin or 0.0)
                ch_max = float(ep_row.cmax or 0.0)

                dist_summary_sql = """
                    SELECT disturbance_type, COUNT(*) as cnt
                    FROM disturbance_events
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND start_time BETWEEN :st AND :et
                    GROUP BY disturbance_type
                """
                dist_result = await session.execute(text(dist_summary_sql), params)
                dist_rows = dist_result.fetchall()
                dist_counts = {r.disturbance_type: int(r.cnt) for r in dist_rows}
                total_dist = sum(dist_counts.values())
                over_cnt = dist_counts.get("OVERPRESSURE", 0)
                under_cnt = dist_counts.get("UNDERPRESSURE", 0)

                avg_balance_sql = """
                    SELECT AVG(balance_index) as avg_bidx
                    FROM balance_analysis_results
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND window_start BETWEEN :st AND :et
                """
                ab_result = await session.execute(text(avg_balance_sql), params)
                ab_row = ab_result.fetchone()
                avg_balance = (
                    float(ab_row.avg_bidx) if ab_row and ab_row.avg_bidx else None
                )

                per_channel_sql = """
                    SELECT channel_id,
                           AVG(pressure_kpa) as pmean,
                           STDDEV(pressure_kpa) as pstd,
                           AVG(theoretical_kpa) as tmean,
                           AVG(deviation_ratio) as dmean
                    FROM earth_pressure_ts
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                    GROUP BY channel_id
                    ORDER BY channel_id
                """
                pc_result = await session.execute(text(per_channel_sql), params)
                pc_rows = pc_result.fetchall()
                per_channel: Dict[str, Dict[str, float]] = {}
                for r in pc_rows:
                    per_channel[f"CH{r.channel_id}"] = {
                        "mean_pressure_kpa": round(float(r.pmean or 0), 3),
                        "std_pressure_kpa": round(float(r.pstd or 0), 3),
                        "mean_theoretical_kpa": round(float(r.tmean or 0), 3),
                        "mean_deviation_ratio": round(float(r.dmean or 0), 5),
                    }

                return StatsSummarySchema(
                    equipment_id=equipment_id,
                    tunnel_section_id=tunnel_section_id,
                    time_span_start=ts_min,
                    time_span_end=ts_max,
                    chainage_span_start=ch_min,
                    chainage_span_end=ch_max,
                    total_records=total_records,
                    total_disturbances=total_dist,
                    overpressure_count=over_cnt,
                    underpressure_count=under_cnt,
                    avg_balance_index=avg_balance,
                    per_channel_stats=per_channel,
                )
        except Exception as e:
            logger.error(f"统计汇总失败: {e}")
            raise BusinessException(
                ErrorCode.DATABASE_ERROR, f"统计汇总失败: {str(e)}"
            ) from e


query_service = QueryService()
