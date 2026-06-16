from fastapi import APIRouter, Request, Body, BackgroundTasks
from typing import Optional

from app.models.schemas import (
    ApiResponse,
    AnalysisRequest,
    AnalysisResponse,
)
from app.services.analysis_service import analysis_service
from app.middleware.logging_middleware import get_trace_id

router = APIRouter(prefix="/analysis", tags=["扰动识别与平衡分析"])


@router.post(
    "/run",
    response_model=ApiResponse,
    summary="执行土压平衡与扰动识别分析",
    description="""
根据指定的设备、标段、时间范围，执行以下分析:
1. 计算理论平衡土压（基于掘进速度、刀盘扭矩、地质参数）
2. 识别超压、欠压扰动区间（基于偏差率阈值+最短持续时间）
3. 提取时域统计特征（均值、标准差、RMS、峭度等20+指标）
4. 逐窗口计算土压平衡指数（0-1，越大越优）

分析失败时自动留存原始时序数据，返回引用ID。
    """,
)
async def run_analysis(
    request: Request,
    body: AnalysisRequest,
):
    result = await analysis_service.run_analysis(body)
    return ApiResponse.success(
        data=result.model_dump(),
        message=(
            f"分析完成: 识别{len(result.disturbance_events)}个扰动事件, "
            f"生成{len(result.balance_results)}条平衡分析, "
            f"处理{result.analyzed_records}条记录"
        ),
        trace_id=get_trace_id(request),
    )


@router.post(
    "/run_async",
    response_model=ApiResponse,
    summary="异步触发分析任务（占位）",
    description="""
分析任务耗时较长时可用此接口异步触发（当前版本为占位，实际与同步接口逻辑一致）。
生产环境可结合Celery/任务队列实现真正的异步。
    """,
)
async def run_analysis_async(
    request: Request,
    body: AnalysisRequest,
    background_tasks: BackgroundTasks,
):
    task_id = f"ANALYSIS_{get_trace_id(request)}"
    background_tasks.add_task(analysis_service.run_analysis, body)
    return ApiResponse.success(
        data={
            "task_id": task_id,
            "equipment_id": body.equipment_id,
            "tunnel_section_id": body.tunnel_section_id,
            "time_range": {
                "start": body.start_time.isoformat(),
                "end": body.end_time.isoformat(),
            },
            "status": "SUBMITTED",
        },
        message=f"分析任务已提交，任务ID: {task_id}",
        trace_id=get_trace_id(request),
    )
