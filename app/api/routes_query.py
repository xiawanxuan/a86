from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Request, Query

from app.models.schemas import (
    ApiResponse,
    QueryRequest,
    DisturbanceQueryRequest,
    PaginatedResponse,
    SectionInfoSchema,
    EquipmentInfoSchema,
    StatsSummarySchema,
)
from app.services.query_service import query_service
from app.middleware.logging_middleware import get_trace_id

router = APIRouter(prefix="/query", tags=["多条件数据查询"])


@router.post(
    "/earth_pressure",
    response_model=ApiResponse,
    summary="多条件查询原始土压时序",
    description="支持按标段、设备、里程范围、时段、通道ID组合查询，返回分页结果，包含理论土压与偏差率。",
)
async def query_earth_pressure(
    request: Request,
    body: QueryRequest,
):
    result = await query_service.query_earth_pressure(body)
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"查询成功，返回{len(result.items)}/{result.total}条记录",
        trace_id=get_trace_id(request),
    )


@router.post(
    "/disturbances",
    response_model=ApiResponse,
    summary="查询扰动识别事件",
    description="按标段、设备、时段、扰动类型、严重程度筛选扰动事件。",
)
async def query_disturbances(
    request: Request,
    body: DisturbanceQueryRequest,
):
    result = await query_service.query_disturbances(body)
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"查询成功，返回{len(result.items)}/{result.total}条扰动事件",
        trace_id=get_trace_id(request),
    )


@router.get(
    "/balance_analysis",
    response_model=ApiResponse,
    summary="查询土压平衡分析结果",
    description="按标段、设备、时段、通道筛选已完成的逐窗口平衡分析结果。",
)
async def query_balance_analysis(
    request: Request,
    tunnel_section_id: Optional[str] = Query(None, description="标段ID"),
    equipment_id: Optional[str] = Query(None, description="设备ID"),
    start_time: Optional[datetime] = Query(None, description="窗口开始时间"),
    end_time: Optional[datetime] = Query(None, description="窗口结束时间"),
    channel_id: Optional[int] = Query(None, ge=1, description="通道ID"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(100, ge=1, le=1000, description="每页条数"),
):
    result = await query_service.query_balance_analysis(
        tunnel_section_id=tunnel_section_id,
        equipment_id=equipment_id,
        start_time=start_time,
        end_time=end_time,
        channel_id=channel_id,
        page=page,
        page_size=page_size,
    )
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"查询成功，返回{len(result.items)}/{result.total}条平衡分析",
        trace_id=get_trace_id(request),
    )


@router.get(
    "/sections",
    response_model=ApiResponse,
    summary="查询隧道标段台账",
    description="返回所有隧道标段基础信息，含地质参数用于平衡土压计算。",
)
async def list_sections(
    request: Request,
    status: Optional[str] = Query(None, pattern="^(ACTIVE|COMPLETED|PAUSED)$"),
):
    result = await query_service.list_sections(status)
    return ApiResponse.success(
        data=[r.model_dump() for r in result],
        message=f"查询成功，共{len(result)}个标段",
        trace_id=get_trace_id(request),
    )


@router.get(
    "/equipments",
    response_model=ApiResponse,
    summary="查询盾构设备台账",
    description="返回盾构设备信息，含直径、通道数、工作状态等。",
)
async def list_equipments(
    request: Request,
    status: Optional[str] = Query(None, pattern="^(IDLE|WORKING|MAINTENANCE)$"),
    section_id: Optional[str] = Query(None, description="当前所在标段ID"),
):
    result = await query_service.list_equipments(status, section_id)
    return ApiResponse.success(
        data=[r.model_dump() for r in result],
        message=f"查询成功，共{len(result)}台设备",
        trace_id=get_trace_id(request),
    )


@router.get(
    "/stats_summary",
    response_model=ApiResponse,
    summary="获取时段统计汇总",
    description="按设备+标段+时段返回综合统计：记录数、扰动分布、平均平衡指数、各通道均值/标准差等。",
)
async def get_stats_summary(
    request: Request,
    equipment_id: str = Query(..., description="设备ID"),
    tunnel_section_id: str = Query(..., description="标段ID"),
    start_time: datetime = Query(..., description="开始时间"),
    end_time: datetime = Query(..., description="结束时间"),
):
    result = await query_service.get_stats_summary(
        equipment_id, tunnel_section_id, start_time, end_time
    )
    return ApiResponse.success(
        data=result.model_dump(),
        message=f"统计汇总完成，共{result.total_records}条记录，{result.total_disturbances}个扰动",
        trace_id=get_trace_id(request),
    )
