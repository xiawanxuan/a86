import io
import pickle
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.io.binary_parser import binary_parser, shard_manager, ParseResult
from app.io.batch_writer import batch_writer
from app.db.mysql_conn import get_mysql_session
from app.db.timescale_conn import AsyncTimescaleSession
from app.models.error_codes import BusinessException, ErrorCode
from app.models.schemas import (
    ShardUploadRequest,
    ShardUploadResponse,
    UploadCompleteRequest,
    UploadCompleteResponse,
)


class DataIngestionService:
    async def _validate_equipment_and_section(
        self, equipment_id: str, tunnel_section_id: str
    ) -> None:
        try:
            async with get_mysql_session() as session:
                stmt = text(
                    "SELECT COUNT(*) FROM shield_equipment WHERE equipment_id = :eq_id"
                )
                result = await session.execute(stmt, {"eq_id": equipment_id})
                eq_count = result.scalar()
                if eq_count == 0:
                    raise BusinessException(ErrorCode.EQUIPMENT_NOT_FOUND)

                stmt = text(
                    "SELECT COUNT(*) FROM tunnel_section WHERE section_id = :sec_id"
                )
                result = await session.execute(stmt, {"sec_id": tunnel_section_id})
                sec_count = result.scalar()
                if sec_count == 0:
                    raise BusinessException(ErrorCode.SECTION_NOT_FOUND)
        except BusinessException:
            raise
        except Exception as e:
            logger.error(f"校验设备/标段失败: {e}")
            raise BusinessException(
                ErrorCode.MYSQL_CONNECTION_FAILED, f"台账库查询失败: {str(e)}"
            ) from e

    async def upload_shard(
        self,
        req: ShardUploadRequest,
        raw_bytes: bytes,
    ) -> ShardUploadResponse:
        await self._validate_equipment_and_section(
            req.equipment_id, req.tunnel_section_id
        )

        if req.shard_id >= req.total_shards:
            raise BusinessException(
                ErrorCode.INVALID_PARAMETER,
                f"分片序号{req.shard_id}必须小于总分片数{req.total_shards}",
            )

        await shard_manager.init_upload(
            upload_id=req.upload_id,
            equipment_id=req.equipment_id,
            tunnel_section_id=req.tunnel_section_id,
            total_shards=req.total_shards,
            data_type=req.data_type,
            channel_count=req.channel_count,
        )

        parsed_count, written_count, all_completed = await shard_manager.add_shard(
            req.upload_id, req.shard_id, raw_bytes, req.checksum
        )

        try:
            if req.data_type == "earth_pressure":
                parse_result: ParseResult = binary_parser.parse_earth_pressure(
                    raw_bytes,
                    req.equipment_id,
                    req.tunnel_section_id,
                    req.channel_count,
                )
            else:
                parse_result = binary_parser.parse_tunneling_params(
                    raw_bytes,
                    req.equipment_id,
                    req.tunnel_section_id,
                )
        except BusinessException:
            raise

        shard_manager.store_parsed_records(req.upload_id, parse_result.records)
        new_parsed = parsed_count + parse_result.count

        written = 0
        if parse_result.records:
            if req.data_type == "earth_pressure":
                written = await batch_writer.write_earth_pressure(parse_result.records)
            else:
                written = await batch_writer.write_tunneling_params(parse_result.records)
            await shard_manager.mark_written(req.upload_id, written)

        next_shard = None
        if not all_completed:
            received = (await shard_manager.get_upload_status(req.upload_id))[
                "received_shards"
            ]
            for i in range(req.total_shards):
                if i not in received:
                    next_shard = i
                    break

        new_written = written_count + written

        return ShardUploadResponse(
            upload_id=req.upload_id,
            shard_id=req.shard_id,
            total_shards=req.total_shards,
            received_records=new_parsed,
            written_records=new_written,
            all_completed=all_completed,
            next_shard_required=next_shard,
        )

    async def complete_upload(
        self, req: UploadCompleteRequest
    ) -> UploadCompleteResponse:
        status = await shard_manager.get_upload_status(req.upload_id)
        if status is None:
            raise BusinessException(ErrorCode.SHARD_NOT_FOUND)

        missing = []
        for i in range(status["total_shards"]):
            if i not in status["received_shards"]:
                missing.append(i)

        if missing:
            raise BusinessException(
                ErrorCode.SHARD_UPLOAD_INCOMPLETE,
                f"缺失分片: {missing}",
                {"missing_shards": missing},
            )

        all_records = shard_manager.get_parsed_records(req.upload_id)
        remaining = len(all_records) - status["written_count"]

        final_written = status["written_count"]
        if remaining > 0:
            try:
                data_type = status["data_type"]
                unwritten_start = status["written_count"]
                pending = all_records[unwritten_start:]
                if pending:
                    if data_type == "earth_pressure":
                        w = await batch_writer.write_earth_pressure(pending)
                    else:
                        w = await batch_writer.write_tunneling_params(pending)
                    final_written += w
            except Exception as e:
                logger.error(f"完整写入时出错: {e}")

        result = await shard_manager.complete_upload(req.upload_id)

        total_records = result["total_records"]
        failed = total_records - final_written

        if failed == 0:
            upload_status = "SUCCESS"
        elif final_written > 0:
            upload_status = "PARTIAL"
        else:
            upload_status = "FAILED"

        await shard_manager.remove_upload(req.upload_id)

        return UploadCompleteResponse(
            upload_id=req.upload_id,
            status=upload_status,
            total_records=total_records,
            total_written=final_written,
            failed_records=failed,
            duration_seconds=round(result["duration_seconds"], 3),
        )

    async def get_upload_status(
        self, upload_id: str
    ) -> Dict[str, Any]:
        status = await shard_manager.get_upload_status(upload_id)
        if status is None:
            raise BusinessException(ErrorCode.SHARD_NOT_FOUND)
        return {
            "upload_id": upload_id,
            "equipment_id": status["equipment_id"],
            "tunnel_section_id": status["tunnel_section_id"],
            "total_shards": status["total_shards"],
            "received_shards_count": len(status["received_shards"]),
            "received_shards": sorted(list(status["received_shards"])),
            "data_type": status["data_type"],
            "channel_count": status["channel_count"],
            "total_parsed": status["total_parsed"],
            "written_count": status["written_count"],
            "started_at": status["started_at"],
        }


ingestion_service = DataIngestionService()
