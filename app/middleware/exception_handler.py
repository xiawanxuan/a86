import traceback
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from loguru import logger

from app.models.error_codes import ErrorCode, BusinessException, get_error_message
from app.models.schemas import ApiResponse
from app.middleware.logging_middleware import get_trace_id


class GlobalExceptionHandler:
    @staticmethod
    def _build_response(
        code: int,
        message: str,
        data: Any = None,
        trace_id: str = "",
        http_status: int = 200,
    ) -> JSONResponse:
        body = ApiResponse(
            code=code,
            message=message,
            data=data,
            trace_id=trace_id,
        ).model_dump(mode="json")
        return JSONResponse(status_code=http_status, content=body)

    @staticmethod
    async def business_exception_handler(
        request: Request, exc: BusinessException
    ) -> JSONResponse:
        tid = get_trace_id(request)
        details_str = f" details={exc.details}" if exc.details else ""
        logger.warning(
            f"BusinessException code={exc.code.value} msg={exc.message}{details_str}"
        )
        return GlobalExceptionHandler._build_response(
            code=exc.code.value,
            message=exc.message,
            data=exc.details if exc.details else None,
            trace_id=tid,
        )

    @staticmethod
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        tid = get_trace_id(request)
        errors = []
        for err in exc.errors():
            loc = " -> ".join(str(p) for p in err.get("loc", []))
            errors.append(
                {
                    "loc": err.get("loc", []),
                    "msg": err.get("msg", ""),
                    "type": err.get("type", ""),
                    "field": loc,
                }
            )
        logger.warning(
            f"ValidationError path={request.url.path} errors={errors}"
        )
        return GlobalExceptionHandler._build_response(
            code=ErrorCode.INVALID_PARAMETER.value,
            message=get_error_message(ErrorCode.INVALID_PARAMETER),
            data={"validation_errors": errors},
            trace_id=tid,
        )

    @staticmethod
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        tid = get_trace_id(request)
        code_map = {
            400: ErrorCode.INVALID_REQUEST,
            401: ErrorCode.AUTH_UNAUTHORIZED,
            403: ErrorCode.AUTH_FORBIDDEN,
            404: ErrorCode.RESOURCE_NOT_FOUND,
            405: ErrorCode.INVALID_REQUEST,
            408: ErrorCode.TIMEOUT_ERROR,
            413: ErrorCode.FILE_TOO_LARGE,
            422: ErrorCode.INVALID_PARAMETER,
            429: ErrorCode.TIMEOUT_ERROR,
            500: ErrorCode.INTERNAL_ERROR,
            502: ErrorCode.DATABASE_ERROR,
            503: ErrorCode.INTERNAL_ERROR,
            504: ErrorCode.TIMEOUT_ERROR,
        }
        err_code = code_map.get(exc.status_code, ErrorCode.INTERNAL_ERROR)
        msg = exc.detail or get_error_message(err_code)
        logger.warning(
            f"HTTPException status={exc.status_code} code={err_code.value} msg={msg}"
        )
        return GlobalExceptionHandler._build_response(
            code=err_code.value,
            message=msg,
            trace_id=tid,
            http_status=200,
        )

    @staticmethod
    async def general_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        tid = get_trace_id(request)
        tb = traceback.format_exc()
        logger.error(
            f"UnhandledException type={type(exc).__name__} "
            f"msg={str(exc)}\n{tb}"
        )
        return GlobalExceptionHandler._build_response(
            code=ErrorCode.INTERNAL_ERROR.value,
            message=get_error_message(ErrorCode.INTERNAL_ERROR),
            data={
                "exception_type": type(exc).__name__,
                "exception_msg": str(exc) if False else "详见服务内部错误，已记录日志",
            },
            trace_id=tid,
        )


def register_exception_handlers(app) -> None:
    from fastapi.exceptions import RequestValidationError
    from starlette.exceptions import HTTPException as StarletteHTTPException

    app.add_exception_handler(
        BusinessException, GlobalExceptionHandler.business_exception_handler
    )
    app.add_exception_handler(
        RequestValidationError, GlobalExceptionHandler.validation_exception_handler
    )
    app.add_exception_handler(
        StarletteHTTPException, GlobalExceptionHandler.http_exception_handler
    )
    app.add_exception_handler(
        Exception, GlobalExceptionHandler.general_exception_handler
    )
