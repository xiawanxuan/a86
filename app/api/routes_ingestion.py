from fastapi import APIRouter, Request, UploadFile, File, Form, Depends, HTTPException, Body
from typing import Optional

from app.models.schemas import (
    ApiResponse,
    ShardUploadRequest,
    ShardUploadResponse,
    UploadCompleteRequest,
    UploadCompleteResponse,
)
from app.services.ingestion_service import ingestion_service
from app.middleware.logging_middleware import get_trace_id

router = APIRouter(prefix="/ingest", tags=["数据接入"])


@router.post(
    "/shard",
    response_model=ApiResponse,
    summary="分片上传土压/掘进二进制时序",
    description="支持大文件分片上传，每片附带MD5校验。支持土压时序和掘进参数两种数据类型。",
    responses={
        200: {"model": ApiResponse},
    },
)
async def upload_shard(
    request: Request,
    upload_id: str = Form(..., description="上传任务唯一ID"),
    equipment_id: str = Form(..., description="盾构设备ID"),
    tunnel_section_id: str = Form(..., description="隧道标段ID"),
    shard_id: int = Form(..., ge=0, description="分片序号，从0开始"),
    total_shards: int = Form(..., ge=1, description="总分片数"),
    checksum: str = Form(..., description="分片MD5校验和"),
    data_type: str = Form(..., pattern="^(earth_pressure|tunneling_params)$", description="数据类型"),
    channel_count: int = Form(8, ge=1, le=32, description="土压通道数量"),
    file: UploadFile = File(..., description="二进制分片文件"),
):
    raw_bytes = await file.read()

    req = ShardUploadRequest(
        upload_id=upload_id,
        equipment_id=equipment_id,
        tunnel_section_id=tunnel_section_id,
        shard_id=shard_id,
        total_shards=total_shards,
        checksum=checksum,
        data_type=data_type,
        channel_count=channel_count,
    )

    result = await ingestion_service.upload_shard(req, raw_bytes)
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"分片{shard_id}上传成功，已写入{result.written_records}条记录",
        trace_id=get_trace_id(request),
    )


@router.post(
    "/complete",
    response_model=ApiResponse,
    summary="完成分片上传任务",
    description="所有分片上传完成后，调用此接口提交完整文件MD5，服务端进行完整性校验并返回最终统计结果。",
)
async def complete_upload(
    request: Request,
    body: UploadCompleteRequest,
):
    result = await ingestion_service.complete_upload(body)
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"上传任务{result.status}，写入{result.total_written}/{result.total_records}条，耗时{result.duration_seconds}s",
        trace_id=get_trace_id(request),
    )


@router.get(
    "/status/{upload_id}",
    response_model=ApiResponse,
    summary="查询上传任务进度",
    description="根据上传任务ID查询已接收的分片数、已解析/写入记录数等状态信息。",
)
async def get_upload_progress(
    request: Request,
    upload_id: str,
):
    result = await ingestion_service.get_upload_status(upload_id)
    return ApiResponse.success(
        data=result,
        message="上传进度查询成功",
        trace_id=get_trace_id(request),
    )
