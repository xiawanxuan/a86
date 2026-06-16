import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Tuple

import httpx
import numpy as np
from loguru import logger
from pydantic import BaseModel, Field

from app.config.settings import settings
from app.config.hyperparams import hyperparams
from app.models.error_codes import ErrorCode, BusinessException
from app.models.schemas import (
    DisturbanceEventSchema,
    BalanceAnalysisResultSchema,
)


class DisturbanceCallbackPayload(BaseModel):
    alert_id: str = Field(..., description="告警唯一ID")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="推送时间")
    equipment_id: str = Field(..., description="设备ID")
    tunnel_section_id: str = Field(..., description="隧道标段ID")
    alert_type: str = Field(..., description="告警类型: OVERPRESSURE/UNDERPRESSURE/IMBALANCE")
    severity_score: float = Field(..., description="严重程度评分(0-1)")

    start_time: datetime = Field(..., description="异常开始时间")
    end_time: datetime = Field(..., description="异常结束时间")
    start_chainage: Optional[float] = Field(None, description="开始里程(m)")
    end_chainage: Optional[float] = Field(None, description="结束里程(m)")

    channel_id: int = Field(..., description="通道ID")
    duration_seconds: float = Field(..., description="持续时长(s)")

    max_pressure_kpa: Optional[float] = Field(None, description="最大土压(kPa)")
    min_pressure_kpa: Optional[float] = Field(None, description="最小土压(kPa)")
    avg_pressure_kpa: Optional[float] = Field(None, description="平均土压(kPa)")
    avg_theoretical_kpa: Optional[float] = Field(None, description="平均理论土压(kPa)")
    max_deviation_ratio: Optional[float] = Field(None, description="最大偏差率")
    avg_deviation_ratio: Optional[float] = Field(None, description="平均偏差率")

    min_balance_index: Optional[float] = Field(None, description="最低平衡指数")
    overpressure_count: Optional[int] = Field(None, description="超压样本数")
    underpressure_count: Optional[int] = Field(None, description="欠压样本数")

    pressure_times: Optional[List[datetime]] = Field(None, description="土压时间序列")
    pressure_values: Optional[List[float]] = Field(None, description="土压值序列(kPa)")
    theoretical_values: Optional[List[float]] = Field(None, description="理论土压序列(kPa)")

    source: str = Field("tunnel_monitor_platform", description="数据来源")

    @classmethod
    def from_disturbance_and_balance(
        cls,
        event: DisturbanceEventSchema,
        balance_results: List[BalanceAnalysisResultSchema],
        equipment_id: str,
        tunnel_section_id: str,
        include_series: bool = False,
        max_series_points: int = 100,
    ) -> "DisturbanceCallbackPayload":
        channel_balances = [
            b for b in balance_results
            if b.channel_id == event.channel_id
            and b.window_end >= event.start_time
            and b.window_start <= event.end_time
        ]

        min_balance = (
            min(b.balance_index for b in channel_balances if b.balance_index is not None)
            if channel_balances else None
        )
        total_over = sum(b.overpressure_count for b in channel_balances) if channel_balances else 0
        total_under = sum(b.underpressure_count for b in channel_balances) if channel_balances else 0
        avg_dev = (
            float(np.mean([b.mean_deviation_ratio for b in channel_balances if b.mean_deviation_ratio is not None]))
            if channel_balances else None
        )

        series_times: Optional[List[datetime]] = None
        series_pressures: Optional[List[float]] = None
        series_theoreticals: Optional[List[float]] = None

        if include_series and event.raw_pressures is not None:
            pressures = event.raw_pressures
            times = event.raw_timestamps
            theoreticals = event.raw_theoreticals
            if pressures is not None and len(pressures) > 0:
                step = max(1, len(pressures) // max_series_points)
                series_pressures = [float(p) for p in pressures[::step]]
                if times is not None and len(times) == len(pressures):
                    series_times = [
                        datetime.fromisoformat(t.isoformat()) if hasattr(t, 'isoformat') else t
                        for t in times[::step]
                    ]
                if theoreticals is not None and len(theoreticals) == len(pressures):
                    series_theoreticals = [float(t) for t in theoreticals[::step]]

        return cls(
            alert_id=str(uuid.uuid4()),
            equipment_id=equipment_id,
            tunnel_section_id=tunnel_section_id,
            alert_type=event.disturbance_type,
            severity_score=event.severity_score or 0.0,
            start_time=event.start_time,
            end_time=event.end_time,
            start_chainage=event.start_chainage,
            end_chainage=event.end_chainage,
            channel_id=event.channel_id or 0,
            duration_seconds=event.duration_seconds or 0.0,
            max_pressure_kpa=event.max_pressure_kpa,
            min_pressure_kpa=event.min_pressure_kpa,
            avg_pressure_kpa=event.avg_pressure_kpa,
            avg_theoretical_kpa=event.avg_theoretical_kpa,
            max_deviation_ratio=event.max_deviation_ratio,
            avg_deviation_ratio=avg_dev,
            min_balance_index=min_balance,
            overpressure_count=total_over,
            underpressure_count=total_under,
            pressure_times=series_times,
            pressure_values=series_pressures,
            theoretical_values=series_theoreticals,
        )


class CallbackPusher:
    _instance = None
    _client: Optional[httpx.AsyncClient] = None
    _queue: Optional[asyncio.Queue] = None
    _worker_task: Optional[asyncio.Task] = None
    _last_push_by_key: Dict[str, datetime] = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def _get_cfg(self) -> Dict[str, Any]:
        return hyperparams.callback

    @property
    def enabled(self) -> bool:
        return settings.CALLBACK_ENABLED and self._get_cfg().get("enabled", False)

    @property
    def _url(self) -> str:
        url = settings.CALLBACK_URL
        if not url:
            raise BusinessException(ErrorCode.CALLBACK_INVALID_URL, "回调URL未配置")
        return url

    async def start(self) -> None:
        if not self.enabled:
            logger.info("回调推送模块未启用")
            return
        cfg = self._get_cfg()
        queue_size = cfg.get("queue_max_size", 100)
        self._queue = asyncio.Queue(maxsize=queue_size)
        timeout = cfg.get("timeout_seconds", 10)
        self._client = httpx.AsyncClient(timeout=timeout)
        self._worker_task = asyncio.create_task(self._worker_loop())
        logger.info(f"回调推送模块已启动，队列容量={queue_size}，目标={self._url}")

    async def stop(self) -> None:
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._queue = None
        self._last_push_by_key.clear()
        logger.info("回调推送模块已停止")

    def _should_trigger(
        self,
        event: DisturbanceEventSchema,
        balances: List[BalanceAnalysisResultSchema],
    ) -> Tuple[bool, str]:
        cfg = self._get_cfg()
        min_duration = cfg.get("threshold_min_duration_seconds", 30)
        min_deviation = cfg.get("threshold_min_deviation_ratio", 0.3)
        max_balance_idx = cfg.get("threshold_balance_index_below", 0.6)
        consecutive_window = cfg.get("consecutive_window_trigger", 3)

        reasons = []
        triggered = False

        if event.duration_seconds and event.duration_seconds >= min_duration:
            triggered = True
            reasons.append(f"持续{event.duration_seconds:.0f}s≥{min_duration}s")

        if event.max_deviation_ratio and abs(event.max_deviation_ratio) >= min_deviation:
            triggered = True
            reasons.append(f"偏差率{event.max_deviation_ratio:.2%}≥{min_deviation:.0%}")

        channel_balances = [
            b for b in balances
            if b.channel_id == event.channel_id
            and b.window_end >= event.start_time
            and b.window_start <= event.end_time
        ]

        if len(channel_balances) >= consecutive_window:
            low_balance_windows = [
                b for b in channel_balances
                if b.balance_index is not None and b.balance_index < max_balance_idx
            ]
            if len(low_balance_windows) >= consecutive_window:
                triggered = True
                reasons.append(
                    f"连续{len(low_balance_windows)}窗口平衡指数<{max_balance_idx}"
                )

        return triggered, ";".join(reasons) if reasons else ""

    def _should_debounce(self, event: DisturbanceEventSchema) -> bool:
        cfg = self._get_cfg()
        debounce_sec = cfg.get("debounce_seconds", 300)
        key = f"{event.equipment_id}:{event.tunnel_section_id}:{event.channel_id}:{event.disturbance_type}"
        now = datetime.utcnow()
        last_push = self._last_push_by_key.get(key)
        if last_push and (now - last_push).total_seconds() < debounce_sec:
            logger.info(f"回调去抖触发，key={key}，上次推送={last_push}")
            return True
        self._last_push_by_key[key] = now
        return False

    async def enqueue_alert(
        self,
        event: DisturbanceEventSchema,
        balance_results: List[BalanceAnalysisResultSchema],
        equipment_id: str,
        tunnel_section_id: str,
    ) -> bool:
        if not self.enabled:
            return False

        triggered, reason = self._should_trigger(event, balance_results)
        if not triggered:
            logger.debug(f"扰动事件未达到推送阈值: {reason}")
            return False

        if self._should_debounce(event):
            return False

        cfg = self._get_cfg()
        include_series = cfg.get("include_pressure_series", True)
        max_points = cfg.get("max_series_points", 100)

        try:
            payload = DisturbanceCallbackPayload.from_disturbance_and_balance(
                event=event,
                balance_results=balance_results,
                equipment_id=equipment_id,
                tunnel_section_id=tunnel_section_id,
                include_series=include_series,
                max_series_points=max_points,
            )
        except Exception as e:
            logger.exception(f"构建回调payload失败: {e}")
            return False

        if self._queue is None:
            logger.warning("回调队列未初始化")
            return False

        try:
            self._queue.put_nowait(payload)
            logger.info(
                f"扰动告警已入队: alert_id={payload.alert_id}, "
                f"type={payload.alert_type}, channel={event.channel_id}, "
                f"duration={payload.duration_seconds:.0f}s"
            )
            return True
        except asyncio.QueueFull:
            err = BusinessException(
                ErrorCode.CALLBACK_QUEUE_FULL,
                f"回调队列已满(容量={self._queue.maxsize})，告警丢弃",
            )
            logger.warning(err.message)
            return False

    async def _worker_loop(self) -> None:
        if self._queue is None:
            return
        cfg = self._get_cfg()
        batch_size = cfg.get("batch_size", 5)

        while True:
            try:
                batch: List[DisturbanceCallbackPayload] = []
                first = await self._queue.get()
                batch.append(first)

                while len(batch) < batch_size and not self._queue.empty():
                    try:
                        batch.append(self._queue.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                try:
                    await self._push_batch(batch)
                except Exception as e:
                    logger.exception(f"推送批次失败: {e}")
                finally:
                    for _ in batch:
                        self._queue.task_done()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception(f"回调工作线程异常: {e}")
                await asyncio.sleep(1)

    async def _push_batch(self, batch: List[DisturbanceCallbackPayload]) -> None:
        if self._client is None:
            return

        cfg = self._get_cfg()
        max_attempts = cfg.get("retry_max_attempts", 3)
        backoff = cfg.get("retry_backoff_seconds", 2)

        for attempt in range(1, max_attempts + 1):
            try:
                headers = self._build_headers()
                data = {
                    "source": "tunnel_monitor",
                    "timestamp": datetime.utcnow().isoformat(),
                    "count": len(batch),
                    "alerts": [p.model_dump(mode="json") for p in batch],
                }
                response = await self._client.post(
                    self._url,
                    json=data,
                    headers=headers,
                )

                if response.status_code == 401 or response.status_code == 403:
                    raise BusinessException(
                        ErrorCode.CALLBACK_AUTH_FAILED,
                        f"回调认证失败，状态码={response.status_code}",
                    )

                response.raise_for_status()
                logger.info(
                    f"回调推送成功: count={len(batch)}, attempt={attempt}, "
                    f"status={response.status_code}"
                )
                return

            except httpx.TimeoutException:
                err = BusinessException(
                    ErrorCode.CALLBACK_TIMEOUT,
                    f"回调请求超时(attempt={attempt}/{max_attempts})",
                )
                if attempt == max_attempts:
                    logger.error(err.message)
                    raise err
                logger.warning(err.message)
                await asyncio.sleep(backoff * attempt)

            except BusinessException:
                raise

            except Exception as e:
                err = BusinessException(
                    ErrorCode.CALLBACK_PUSH_FAILED,
                    f"回调推送失败(attempt={attempt}/{max_attempts}): {str(e)}",
                )
                if attempt == max_attempts:
                    logger.error(err.message)
                    raise err
                logger.warning(err.message)
                await asyncio.sleep(backoff * attempt)

    def _build_headers(self) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": f"TunnelMonitor/{settings.APP_VERSION}",
        }
        if settings.CALLBACK_API_KEY:
            header = settings.CALLBACK_AUTH_HEADER
            scheme = settings.CALLBACK_AUTH_SCHEME
            headers[header] = f"{scheme} {settings.CALLBACK_API_KEY}".strip()
        return headers


callback_pusher = CallbackPusher()
