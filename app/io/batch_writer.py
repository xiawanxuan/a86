import asyncio
from typing import List, Any, Callable, TypeVar, Optional, Dict
from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.db.timescale_conn import AsyncTimescaleSession
from app.models.error_codes import BusinessException, ErrorCode
from app.models.schemas import EarthPressureRecord, TunnelingParamsRecord

T = TypeVar("T")


class BatchWriter:
    def __init__(self):
        self.batch_size = settings.BATCH_WRITE_SIZE
        self.max_concurrent = settings.MAX_CONCURRENT_WRITES
        self._semaphore = asyncio.Semaphore(self.max_concurrent)

    @staticmethod
    def _chunk_list(lst: List[T], size: int) -> List[List[T]]:
        return [lst[i : i + size] for i in range(0, len(lst), size)]

    async def _write_earth_pressure_chunk(
        self, session: AsyncSession, chunk: List[EarthPressureRecord]
    ) -> int:
        if not chunk:
            return 0

        params = []
        for r in chunk:
            params.append(
                {
                    "t": r.time,
                    "eq": r.equipment_id,
                    "sec": r.tunnel_section_id,
                    "chg": r.chainage,
                    "cid": r.channel_id,
                    "cname": r.channel_name,
                    "pres": r.pressure_kpa,
                }
            )

        stmt = text(
            """
            INSERT INTO earth_pressure_ts (
                time, equipment_id, tunnel_section_id, chainage,
                channel_id, channel_name, pressure_kpa, uploaded_at
            ) VALUES (
                :t, :eq, :sec, :chg, :cid, :cname, :pres, NOW()
            )
            """
        )
        await session.execute(stmt, params)
        return len(chunk)

    async def _write_tunneling_params_chunk(
        self, session: AsyncSession, chunk: List[TunnelingParamsRecord]
    ) -> int:
        if not chunk:
            return 0

        params = []
        for r in chunk:
            params.append(
                {
                    "t": r.time,
                    "eq": r.equipment_id,
                    "sec": r.tunnel_section_id,
                    "chg": r.chainage,
                    "speed": r.thrust_speed_mm_min,
                    "torque": r.cutter_torque_knm,
                    "thrust": r.total_thrust_kn,
                    "screw": r.screw_speed_rpm,
                }
            )

        stmt = text(
            """
            INSERT INTO tunneling_params_ts (
                time, equipment_id, tunnel_section_id, chainage,
                thrust_speed_mm_min, cutter_torque_knm, total_thrust_kn,
                screw_speed_rpm, uploaded_at
            ) VALUES (
                :t, :eq, :sec, :chg, :speed, :torque, :thrust, :screw, NOW()
            )
            """
        )
        await session.execute(stmt, params)
        return len(chunk)

    async def _execute_chunk(
        self,
        write_fn: Callable[[AsyncSession, List[T]], int],
        chunk: List[T],
    ) -> int:
        async with self._semaphore:
            try:
                async with AsyncTimescaleSession() as session:
                    try:
                        count = await write_fn(session, chunk)
                        await session.commit()
                        return count
                    except Exception:
                        await session.rollback()
                        raise
            except Exception as e:
                logger.error(f"批量写入失败: {e}, chunk_size={len(chunk)}")
                raise BusinessException(
                    ErrorCode.BATCH_WRITE_FAILED, details={"error": str(e)}
                ) from e

    async def write_earth_pressure(
        self, records: List[EarthPressureRecord], progress_cb: Optional[Callable[[int], None]] = None
    ) -> int:
        if not records:
            return 0

        chunks = self._chunk_list(records, self.batch_size)
        total_written = 0

        tasks = [
            self._execute_chunk(self._write_earth_pressure_chunk, chunk) for chunk in chunks
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"第{i}批写入失败: {result}")
                continue
            total_written += result
            if progress_cb:
                progress_cb(result)

        if total_written == 0 and records:
            raise BusinessException(ErrorCode.BATCH_WRITE_FAILED, "所有批次写入均失败")

        return total_written

    async def write_tunneling_params(
        self, records: List[TunnelingParamsRecord], progress_cb: Optional[Callable[[int], None]] = None
    ) -> int:
        if not records:
            return 0

        chunks = self._chunk_list(records, self.batch_size)
        total_written = 0

        tasks = [
            self._execute_chunk(self._write_tunneling_params_chunk, chunk)
            for chunk in chunks
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"掘进参数第{i}批写入失败: {result}")
                continue
            total_written += result
            if progress_cb:
                progress_cb(result)

        return total_written

    async def update_theoretical_pressure(
        self,
        equipment_id: str,
        tunnel_section_id: str,
        start_time: Any,
        end_time: Any,
        gamma: float = 18.0,
        k0: float = 0.5,
        avg_depth: float = 15.0,
        safety_margin: float = 0.05,
    ) -> int:
        base_theoretical = gamma * avg_depth * (1 + k0) * (1 + safety_margin)

        async with AsyncTimescaleSession() as session:
            try:
                count_sql = text(
                    """
                    SELECT COUNT(*) FROM earth_pressure_ts
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                      AND theoretical_kpa IS NULL
                    """
                )
                cnt_result = await session.execute(
                    count_sql,
                    {
                        "eq_id": equipment_id,
                        "sec_id": tunnel_section_id,
                        "st": start_time,
                        "et": end_time,
                    },
                )
                total_null = int(cnt_result.scalar() or 0)

                update_sql = text(
                    """
                    UPDATE earth_pressure_ts
                    SET theoretical_kpa = :theo,
                        deviation_ratio = CASE
                            WHEN :theo != 0 THEN (pressure_kpa - :theo) / :theo
                            ELSE 0
                        END
                    WHERE equipment_id = :eq_id
                      AND tunnel_section_id = :sec_id
                      AND time BETWEEN :st AND :et
                      AND theoretical_kpa IS NULL
                    """
                )
                await session.execute(
                    update_sql,
                    {
                        "theo": base_theoretical,
                        "eq_id": equipment_id,
                        "sec_id": tunnel_section_id,
                        "st": start_time,
                        "et": end_time,
                    },
                )
                await session.commit()
                return total_null
            except Exception:
                await session.rollback()
                raise

    async def save_failed_raw_data(
        self,
        equipment_id: str,
        tunnel_section_id: str,
        data_type: str,
        start_time: Any,
        end_time: Any,
        raw_blob: bytes,
        record_count: int,
        error_message: str,
        error_code: str,
    ) -> int:
        async with AsyncTimescaleSession() as session:
            try:
                stmt = text(
                    """
                    INSERT INTO failed_analysis_raw_data (
                        equipment_id, tunnel_section_id, data_type,
                        start_time, end_time, raw_data_blob, record_count,
                        error_message, error_code, created_at
                    ) VALUES (
                        :eq, :sec, :dtype, :st, :et, :blob, :rcnt,
                        :emsg, :ecode, NOW()
                    )
                    RETURNING failure_id
                    """
                )
                result = await session.execute(
                    stmt,
                    {
                        "eq": equipment_id,
                        "sec": tunnel_section_id,
                        "dtype": data_type,
                        "st": start_time,
                        "et": end_time,
                        "blob": raw_blob,
                        "rcnt": record_count,
                        "emsg": error_message,
                        "ecode": error_code,
                    },
                )
                await session.commit()
                row = result.fetchone()
                return int(row[0]) if row else 0
            except Exception as e:
                await session.rollback()
                logger.error(f"保存失败原始数据异常: {e}")
                raise BusinessException(
                    ErrorCode.DATABASE_ERROR,
                    f"留存原始数据失败: {str(e)}",
                ) from e

    async def save_disturbance_events(
        self, events: List[Dict[str, Any]]
    ) -> int:
        if not events:
            return 0

        async with AsyncTimescaleSession() as session:
            try:
                stmt = text(
                    """
                    INSERT INTO disturbance_events (
                        equipment_id, tunnel_section_id, disturbance_type,
                        start_time, end_time, start_chainage, end_chainage,
                        channel_id, max_pressure_kpa, min_pressure_kpa,
                        avg_pressure_kpa, avg_theoretical_kpa, max_deviation_ratio,
                        severity_score, duration_seconds, raw_data_ref,
                        analysis_status, error_message, created_at
                    ) VALUES (
                        :eq, :sec, :dtype, :st, :et, :schg, :echg,
                        :cid, :pmax, :pmin, :pavg, :tavg, :dmax,
                        :sev, :dur, :ref, :status, :emsg, NOW()
                    )
                    """
                )
                await session.execute(stmt, events)
                await session.commit()
                return len(events)
            except Exception:
                await session.rollback()
                raise

    async def save_balance_analysis(
        self, results: List[Dict[str, Any]]
    ) -> int:
        if not results:
            return 0

        async with AsyncTimescaleSession() as session:
            try:
                stmt = text(
                    """
                    INSERT INTO balance_analysis_results (
                        equipment_id, tunnel_section_id, window_start, window_end,
                        start_chainage, end_chainage, channel_id,
                        mean_pressure_kpa, std_pressure_kpa, mean_theoretical_kpa,
                        mean_deviation_ratio, overpressure_count, underpressure_count,
                        balance_index, feature_vector, analysis_status, error_message, created_at
                    ) VALUES (
                        :eq, :sec, :wst, :wet, :schg, :echg, :cid,
                        :pmean, :pstd, :tmean, :dmean, :ocnt, :ucnt,
                        :bidx, :fvec::jsonb, :status, :emsg, NOW()
                    )
                    """
                )
                await session.execute(stmt, results)
                await session.commit()
                return len(results)
            except Exception:
                await session.rollback()
                raise


batch_writer = BatchWriter()
