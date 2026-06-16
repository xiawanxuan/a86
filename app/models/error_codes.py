from enum import IntEnum
from typing import Dict, Any, Optional


class ErrorCode(IntEnum):
    SUCCESS = 0

    INVALID_REQUEST = 10001
    INVALID_PARAMETER = 10002
    MISSING_REQUIRED_FIELD = 10003
    INVALID_DATA_FORMAT = 10004
    INVALID_TIMESTAMP = 10005

    AUTH_UNAUTHORIZED = 20001
    AUTH_FORBIDDEN = 20002
    AUTH_TOKEN_EXPIRED = 20003

    RESOURCE_NOT_FOUND = 30001
    EQUIPMENT_NOT_FOUND = 30002
    SECTION_NOT_FOUND = 30003
    CHANNEL_NOT_FOUND = 30004
    SHARD_NOT_FOUND = 30005

    DATA_INGESTION_FAILED = 40001
    BINARY_PARSE_FAILED = 40002
    BATCH_WRITE_FAILED = 40003
    SHARD_UPLOAD_INCOMPLETE = 40004
    SHARD_CHECKSUM_MISMATCH = 40005
    INVALID_CHANNEL_COUNT = 40006

    ANALYSIS_FAILED = 50001
    FEATURE_EXTRACTION_FAILED = 50002
    BALANCE_CALCULATION_FAILED = 50003
    DISTURBANCE_DETECTION_FAILED = 50004
    INSUFFICIENT_DATA = 50005
    RAW_DATA_SAVED = 50099

    CALLBACK_PUSH_FAILED = 80001
    CALLBACK_TIMEOUT = 80002
    CALLBACK_AUTH_FAILED = 80003
    CALLBACK_QUEUE_FULL = 80004
    CALLBACK_INVALID_URL = 80005

    DATABASE_ERROR = 60001
    TIMESCALE_CONNECTION_FAILED = 60002
    MYSQL_CONNECTION_FAILED = 60003
    TIMEOUT_ERROR = 60004
    DEADLOCK_ERROR = 60005

    FILE_ERROR = 70001
    FILE_TOO_LARGE = 70002
    FILE_CORRUPTED = 70003

    INTERNAL_ERROR = 99999


ERROR_MESSAGES: Dict[ErrorCode, str] = {
    ErrorCode.SUCCESS: "操作成功",

    ErrorCode.INVALID_REQUEST: "无效的请求",
    ErrorCode.INVALID_PARAMETER: "参数错误",
    ErrorCode.MISSING_REQUIRED_FIELD: "缺少必填字段",
    ErrorCode.INVALID_DATA_FORMAT: "数据格式错误",
    ErrorCode.INVALID_TIMESTAMP: "时间戳无效",

    ErrorCode.AUTH_UNAUTHORIZED: "未认证",
    ErrorCode.AUTH_FORBIDDEN: "无权限访问",
    ErrorCode.AUTH_TOKEN_EXPIRED: "令牌已过期",

    ErrorCode.RESOURCE_NOT_FOUND: "资源不存在",
    ErrorCode.EQUIPMENT_NOT_FOUND: "盾构设备不存在",
    ErrorCode.SECTION_NOT_FOUND: "隧道标段不存在",
    ErrorCode.CHANNEL_NOT_FOUND: "通道不存在",
    ErrorCode.SHARD_NOT_FOUND: "分片不存在",

    ErrorCode.DATA_INGESTION_FAILED: "数据接入失败",
    ErrorCode.BINARY_PARSE_FAILED: "二进制数据解析失败",
    ErrorCode.BATCH_WRITE_FAILED: "批量写入失败",
    ErrorCode.SHARD_UPLOAD_INCOMPLETE: "分片上传不完整",
    ErrorCode.SHARD_CHECKSUM_MISMATCH: "分片校验和不匹配",
    ErrorCode.INVALID_CHANNEL_COUNT: "通道数量不匹配",

    ErrorCode.ANALYSIS_FAILED: "分析失败",
    ErrorCode.FEATURE_EXTRACTION_FAILED: "特征提取失败",
    ErrorCode.BALANCE_CALCULATION_FAILED: "平衡计算失败",
    ErrorCode.DISTURBANCE_DETECTION_FAILED: "扰动识别失败",
    ErrorCode.INSUFFICIENT_DATA: "数据量不足",
    ErrorCode.RAW_DATA_SAVED: "分析失败，原始数据已留存",

    ErrorCode.CALLBACK_PUSH_FAILED: "回调推送失败",
    ErrorCode.CALLBACK_TIMEOUT: "回调请求超时",
    ErrorCode.CALLBACK_AUTH_FAILED: "回调认证失败",
    ErrorCode.CALLBACK_QUEUE_FULL: "回调队列已满",
    ErrorCode.CALLBACK_INVALID_URL: "回调URL无效",

    ErrorCode.DATABASE_ERROR: "数据库错误",
    ErrorCode.TIMESCALE_CONNECTION_FAILED: "时序库连接失败",
    ErrorCode.MYSQL_CONNECTION_FAILED: "台账库连接失败",
    ErrorCode.TIMEOUT_ERROR: "操作超时",
    ErrorCode.DEADLOCK_ERROR: "数据库死锁",

    ErrorCode.FILE_ERROR: "文件错误",
    ErrorCode.FILE_TOO_LARGE: "文件过大",
    ErrorCode.FILE_CORRUPTED: "文件已损坏",

    ErrorCode.INTERNAL_ERROR: "内部服务器错误",
}


def get_error_message(code: ErrorCode) -> str:
    return ERROR_MESSAGES.get(code, "未知错误")


class BusinessException(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ):
        self.code = code
        self.message = message or get_error_message(code)
        self.details = details or {}
        super().__init__(self.message)
