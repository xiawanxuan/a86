from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config.settings import settings
from app.config.hyperparams import hyperparams
from app.middleware.logging_middleware import LoggingSetup, RequestLoggingMiddleware
from app.middleware.exception_handler import register_exception_handlers
from app.db.timescale_conn import close_timescale
from app.db.mysql_conn import close_mysql
from app.services.callback_pusher import callback_pusher

from app.api.routes_ingestion import router as ingestion_router
from app.api.routes_analysis import router as analysis_router
from app.api.routes_query import router as query_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    LoggingSetup.setup()

    from loguru import logger

    logger.info(f"启动 {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.info(f"超参数加载完成: ep_balance keys={list(hyperparams.ep_balance.keys())}")
    logger.info(f"时序库地址: {settings.timescale_url.split('@')[-1] if '@' in settings.timescale_url else '***'}")
    logger.info(f"台账库地址: {settings.mysql_url.split('@')[-1] if '@' in settings.mysql_url else '***'}")

    await callback_pusher.start()

    yield

    logger.info("正在关闭回调推送模块...")
    await callback_pusher.stop()

    logger.info("正在关闭数据库连接...")
    await close_timescale()
    await close_mysql()
    logger.info("服务已正常停止")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        description="""
# 城市隧道盾构施工监测平台 - 后端 API

## 功能概览

### 1. 时序数据接入层 (`/api/v1/ingest`)
- **分片上传**：支持大文件长时二进制时序分片上传（MD5校验）
- **数据类型**：土仓多路土压 (earth_pressure)、掘进参数 (tunneling_params)
- **高并发写入**：批量 + 并发 + 连接池

### 2. 扰动识别与平衡分析 (`/api/v1/analysis`)
- **理论平衡土压**：结合掘进速度、刀盘扭矩、地质参数（重度、侧压力系数、埋深）
- **超/欠压扰动区间识别**：偏差率阈值 + 最短持续时间 + 同事件间隙合并
- **时域特征提取**：均值/STD/RMS/分位数/峭度/变化率 等 20+ 指标
- **土压平衡指数**：正常率(50%) + 偏差率(35%) + 稳定性(15%)

### 3. 多条件查询接口 (`/api/v1/query`)
- 原始土压查询：按标段/设备/里程/时段/通道组合查询
- 扰动事件查询：类型/严重程度筛选
- 平衡分析查询、台账查询、时段统计汇总

### 4. 全局异常与错误码
- 统一 `{code, message, data, trace_id}` 响应结构
- 分析失败自动留存原始时序 (`failed_analysis_raw_data` 表)
- 错误码详见 `app/models/error_codes.py`
        """,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        terms_of_service="https://example.com/terms/",
        contact={
            "name": "盾构监测平台开发组",
            "email": "tunnel-monitor@example.com",
        },
        license_info={
            "name": "内部专用",
            "url": "https://example.com/license",
        },
    )

    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*", "X-Trace-Id"],
        expose_headers=["X-Trace-Id", "X-Process-Time-Ms"],
    )

    register_exception_handlers(app)

    app.include_router(ingestion_router, prefix="/api/v1")
    app.include_router(analysis_router, prefix="/api/v1")
    app.include_router(query_router, prefix="/api/v1")

    @app.get(
        "/health",
        tags=["系统"],
        summary="健康检查",
        description="返回服务健康状态、版本、运行模式",
    )
    async def health_check():
        return {
            "status": "ok",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "debug": settings.DEBUG,
            "timestamp": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        }

    @app.get(
        "/",
        tags=["系统"],
        summary="服务根路径",
        description="返回服务基本信息与文档入口",
    )
    async def root():
        return {
            "name": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "docs": "/docs",
            "redoc": "/redoc",
            "openapi": "/openapi.json",
            "endpoints": {
                "ingestion": "/api/v1/ingest",
                "analysis": "/api/v1/analysis",
                "query": "/api/v1/query",
            },
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        workers=1 if settings.DEBUG else 4,
        log_level=settings.LOG_LEVEL.lower(),
    )
