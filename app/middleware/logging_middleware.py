import sys
import uuid
import time
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

from loguru import logger
from fastapi import Request, Response, FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from app.config.settings import settings


class LoggingSetup:
    _initialized = False

    @classmethod
    def setup(cls) -> None:
        if cls._initialized:
            return

        log_dir = Path(settings.LOG_DIR)
        log_dir.mkdir(parents=True, exist_ok=True)

        logger.remove()

        log_fmt = (
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{line}</cyan> | "
            "<magenta>{extra[trace_id]}</magenta> | "
            "{message}"
        )

        logger.configure(extra={"trace_id": "-"})

        logger.add(
            sys.stdout,
        level=settings.LOG_LEVEL,
            format=log_fmt,
            enqueue=True,
            backtrace=settings.DEBUG,
            diagnose=settings.DEBUG,
        )

        log_cfg = {
            "rotation": "500 MB",
            "retention": "30 days",
            "compression": "zip",
        }

        logger.add(
            log_dir / "app_{time:YYYY-MM-DD}.log",
            level="DEBUG",
            format=log_fmt,
            rotation=log_cfg["rotation"],
            retention=log_cfg["retention"],
            compression=log_cfg["compression"],
            enqueue=True,
            encoding="utf-8",
            backtrace=True,
            diagnose=False,
        )

        logger.add(
            log_dir / "error_{time:YYYY-MM-DD}.log",
            level="ERROR",
            format=log_fmt,
            rotation=log_cfg["rotation"],
            retention=log_cfg["retention"],
            compression=log_cfg["compression"],
            enqueue=True,
            encoding="utf-8",
            backtrace=True,
            diagnose=True,
        )

        cls._initialized = True
        logger.info("Logging initialized")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:
        trace_id = request.headers.get("X-Trace-Id") or str(uuid.uuid4())
        start_time = time.perf_counter()
        request.state.trace_id = trace_id

        with logger.contextualize(trace_id=trace_id):
            logger.info(
                f"REQ {request.method} {request.url.path} "
                f"client={request.client.host if request.client else 'unknown'} "
                f"ua={request.headers.get('user-agent', 'unknown')[:80]}"
            )

            try:
                response: Response = await call_next(request)
                process_time = (time.perf_counter() - start_time) * 1000
                response.headers["X-Trace-Id"] = trace_id
                response.headers["X-Process-Time-Ms"] = f"{process_time:.2f}"

                logger.info(
                    f"RESP {request.method} {request.url.path} "
                    f"status={response.status_code} "
                    f"cost={process_time:.2f}ms"
                )
                return response
            except Exception as e:
                process_time = (time.perf_counter() - start_time) * 1000
                logger.error(
                    f"UNHANDLED_EXC {request.method} {request.url.path} "
                    f"cost={process_time:.2f}ms error={type(e).__name__}: {str(e)}"
                )
                raise


def get_trace_id(request: Optional[Request] = None) -> str:
    if request is not None and hasattr(request.state, "trace_id"):
        return request.state.trace_id
    return str(uuid.uuid4())
