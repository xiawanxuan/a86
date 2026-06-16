import struct
import hashlib
import asyncio
from datetime import datetime, timezone
from typing import List, Tuple, Optional, Dict, Any
from dataclasses import dataclass
import numpy as np

from app.config.hyperparams import hyperparams
from app.models.error_codes import BusinessException, ErrorCode
from app.models.schemas import (
    EarthPressureRecord,
    TunnelingParamsRecord,
)


@dataclass
class ParseResult:
    records: List[Any]
    count: int
    time_min: Optional[datetime]
    time_max: Optional[datetime]
    chainage_min: Optional[float]
    chainage_max: Optional[float]


class BinaryTimeSeriesParser:
    def __init__(self):
        ts_io_cfg = hyperparams.ts_io.get("binary_format", {})
        self.header_size = ts_io_cfg.get("header_size_bytes", 32)
        self.timestamp_format = ts_io_cfg.get("timestamp_format", "uint64")
        self.value_format = ts_io_cfg.get("value_format", "float32")
        self.default_channel_count = ts_io_cfg.get("channel_count", 8)
        self.default_channel_names = ts_io_cfg.get(
            "channel_names", [f"EP{i+1}" for i in range(self.default_channel_count)]
        )
        self.big_endian = ts_io_cfg.get("big_endian", False)
        self._endian_char = ">" if self.big_endian else "<"

        self._ts_size_map = {"uint64": 8, "uint32": 4, "int64": 8, "int32": 4}
        self._val_size_map = {"float32": 4, "float64": 8, "int32": 4}
        self._ts_struct_map = {
            "uint64": "Q",
            "uint32": "I",
            "int64": "q",
            "int32": "i",
        }
        self._val_struct_map = {
            "float32": "f",
            "float64": "d",
            "int32": "i",
        }

    def _get_ts_size(self) -> int:
        return self._ts_size_map.get(self.timestamp_format, 8)

    def _get_val_size(self) -> int:
        return self._val_size_map.get(self.value_format, 4)

    def _unpack_timestamp(self, raw: bytes, offset: int) -> Tuple[int, int]:
        fmt = self._endian_char + self._ts_struct_map.get(self.timestamp_format, "Q")
        ts = struct.unpack_from(fmt, raw, offset)[0]
        return ts, offset + self._get_ts_size()

    def _unpack_value(self, raw: bytes, offset: int) -> Tuple[float, int]:
        fmt = self._endian_char + self._val_struct_map.get(self.value_format, "f")
        val = struct.unpack_from(fmt, raw, offset)[0]
        return float(val), offset + self._get_val_size()

    @staticmethod
    def _ts_to_datetime(ts: int) -> datetime:
        if ts > 10**15:
            return datetime.fromtimestamp(ts / 1_000_000_000, tz=timezone.utc)
        elif ts > 10**12:
            return datetime.fromtimestamp(ts / 1_000_000, tz=timezone.utc)
        elif ts > 10**9:
            return datetime.fromtimestamp(ts / 1_000, tz=timezone.utc)
        else:
            return datetime.fromtimestamp(ts, tz=timezone.utc)

    def parse_header(self, raw: bytes) -> Dict[str, Any]:
        if len(raw) < self.header_size:
            raise BusinessException(
                ErrorCode.INVALID_DATA_FORMAT,
                f"数据长度不足，头部需要{self.header_size}字节",
            )
        header = {
            "magic": struct.unpack_from("<I", raw, 0)[0],
            "version": struct.unpack_from("<H", raw, 4)[0],
            "channel_count": struct.unpack_from("<H", raw, 6)[0],
            "record_count": struct.unpack_from("<I", raw, 8)[0],
            "start_timestamp": struct.unpack_from("<Q", raw, 12)[0],
            "end_timestamp": struct.unpack_from("<Q", raw, 20)[0],
            "reserved": struct.unpack_from("<I", raw, 28)[0],
        }
        return header

    def parse_earth_pressure(
        self,
        raw: bytes,
        equipment_id: str,
        tunnel_section_id: str,
        channel_count: Optional[int] = None,
        channel_names: Optional[List[str]] = None,
    ) -> ParseResult:
        try:
            header = self.parse_header(raw)
            if channel_count is None:
                channel_count = header["channel_count"] or self.default_channel_count
            if channel_names is None:
                channel_names = self.default_channel_names[:channel_count]

            if channel_count != len(channel_names):
                raise BusinessException(
                    ErrorCode.INVALID_CHANNEL_COUNT,
                    f"通道数量{channel_count}与通道名列表长度{len(channel_names)}不匹配",
                )

            ts_size = self._get_ts_size()
            val_size = self._get_val_size()
            record_size = ts_size + 8 + channel_count * val_size

            offset = self.header_size
            remaining = len(raw) - offset
            num_records = header["record_count"] or remaining // record_size

            records: List[EarthPressureRecord] = []
            time_min: Optional[datetime] = None
            time_max: Optional[datetime] = None
            chainage_min: Optional[float] = None
            chainage_max: Optional[float] = None

            ts_arr = np.empty(num_records, dtype=np.int64)
            chain_arr = np.empty(num_records, dtype=np.float64)
            val_matrix = np.empty((num_records, channel_count), dtype=np.float32)

            for i in range(num_records):
                ts_raw, offset = self._unpack_timestamp(raw, offset)
                chainage, offset = struct.unpack_from("<d", raw, offset)
                offset2 = offset
                vals = []
                for _ in range(channel_count):
                    v, offset2 = self._unpack_value(raw, offset2)
                    vals.append(v)
                offset = offset2

                ts_arr[i] = ts_raw
                chain_arr[i] = chainage
                val_matrix[i, :] = vals

            for i in range(num_records):
                dt = self._ts_to_datetime(int(ts_arr[i]))
                ch = float(chain_arr[i])

                if time_min is None or dt < time_min:
                    time_min = dt
                if time_max is None or dt > time_max:
                    time_max = dt
                if chainage_min is None or ch < chainage_min:
                    chainage_min = ch
                if chainage_max is None or ch > chainage_max:
                    chainage_max = ch

                for cid in range(channel_count):
                    records.append(
                        EarthPressureRecord(
                            time=dt,
                            equipment_id=equipment_id,
                            tunnel_section_id=tunnel_section_id,
                            chainage=ch,
                            channel_id=cid + 1,
                            channel_name=channel_names[cid],
                            pressure_kpa=float(val_matrix[i, cid]),
                        )
                    )

            return ParseResult(
                records=records,
                count=len(records),
                time_min=time_min,
                time_max=time_max,
                chainage_min=chainage_min,
                chainage_max=chainage_max,
            )
        except (struct.error, IndexError) as e:
            raise BusinessException(
                ErrorCode.BINARY_PARSE_FAILED, f"二进制土压数据解析失败: {str(e)}"
            ) from e

    def parse_tunneling_params(
        self,
        raw: bytes,
        equipment_id: str,
        tunnel_section_id: str,
    ) -> ParseResult:
        try:
            header = self.parse_header(raw)
            ts_size = self._get_ts_size()
            record_size = ts_size + 4 * 8

            offset = self.header_size
            num_records = header["record_count"] or (len(raw) - offset) // record_size

            records: List[TunnelingParamsRecord] = []
            time_min: Optional[datetime] = None
            time_max: Optional[datetime] = None
            chainage_min: Optional[float] = None
            chainage_max: Optional[float] = None

            for _ in range(num_records):
                ts_raw, offset = self._unpack_timestamp(raw, offset)
                vals = struct.unpack_from("<dddd", raw, offset)
                offset += 32

                dt = self._ts_to_datetime(int(ts_raw))
                chainage = float(vals[0])
                thrust_speed = float(vals[1]) if vals[1] > 0 else None
                cutter_torque = float(vals[2]) if vals[2] > 0 else None
                total_thrust = float(vals[3]) if vals[3] > 0 else None

                if time_min is None or dt < time_min:
                    time_min = dt
                if time_max is None or dt > time_max:
                    time_max = dt
                if chainage_min is None or chainage < chainage_min:
                    chainage_min = chainage
                if chainage_max is None or chainage > chainage_max:
                    chainage_max = chainage

                records.append(
                    TunnelingParamsRecord(
                        time=dt,
                        equipment_id=equipment_id,
                        tunnel_section_id=tunnel_section_id,
                        chainage=chainage,
                        thrust_speed_mm_min=thrust_speed,
                        cutter_torque_knm=cutter_torque,
                        total_thrust_kn=total_thrust,
                        screw_speed_rpm=None,
                    )
                )

            return ParseResult(
                records=records,
                count=len(records),
                time_min=time_min,
                time_max=time_max,
                chainage_min=chainage_min,
                chainage_max=chainage_max,
            )
        except (struct.error, IndexError) as e:
            raise BusinessException(
                ErrorCode.BINARY_PARSE_FAILED, f"二进制掘进参数解析失败: {str(e)}"
            ) from e

    @staticmethod
    def compute_checksum(raw: bytes) -> str:
        return hashlib.md5(raw).hexdigest()


class ShardUploadManager:
    def __init__(self):
        self._uploads: Dict[str, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._shard_dir_cfg = hyperparams.ts_io.get("shard", {})

    async def init_upload(
        self,
        upload_id: str,
        equipment_id: str,
        tunnel_section_id: str,
        total_shards: int,
        data_type: str,
        channel_count: int = 8,
    ) -> None:
        async with self._lock:
            if upload_id not in self._uploads:
                self._uploads[upload_id] = {
                    "equipment_id": equipment_id,
                    "tunnel_section_id": tunnel_section_id,
                    "total_shards": total_shards,
                    "received_shards": set(),
                    "data_type": data_type,
                    "channel_count": channel_count,
                    "parsed_records": [],
                    "written_count": 0,
                    "total_parsed": 0,
                    "started_at": datetime.now(timezone.utc),
                    "checksums": {},
                }

    async def add_shard(
        self,
        upload_id: str,
        shard_id: int,
        data: bytes,
        checksum: str,
    ) -> Tuple[int, int, bool]:
        async with self._lock:
            upload = self._uploads.get(upload_id)
            if upload is None:
                raise BusinessException(ErrorCode.SHARD_NOT_FOUND)

            actual_checksum = BinaryTimeSeriesParser.compute_checksum(data)
            if actual_checksum != checksum:
                raise BusinessException(ErrorCode.SHARD_CHECKSUM_MISMATCH)

            upload["checksums"][shard_id] = checksum
            upload["received_shards"].add(shard_id)

            all_completed = len(upload["received_shards"]) >= upload["total_shards"]
            parsed_count = len(upload["parsed_records"])
            return parsed_count, upload["written_count"], all_completed

    def store_parsed_records(self, upload_id: str, records: List[Any]) -> None:
        upload = self._uploads.get(upload_id)
        if upload is not None:
            upload["parsed_records"].extend(records)
            upload["total_parsed"] += len(records)

    async def mark_written(self, upload_id: str, count: int) -> None:
        async with self._lock:
            upload = self._uploads.get(upload_id)
            if upload is not None:
                upload["written_count"] += count

    async def get_upload_status(
        self, upload_id: str
    ) -> Optional[Dict[str, Any]]:
        async with self._lock:
            return self._uploads.get(upload_id)

    def get_parsed_records(self, upload_id: str) -> List[Any]:
        upload = self._uploads.get(upload_id)
        return upload["parsed_records"] if upload else []

    async def complete_upload(self, upload_id: str) -> Dict[str, Any]:
        async with self._lock:
            upload = self._uploads.get(upload_id)
            if upload is None:
                raise BusinessException(ErrorCode.SHARD_NOT_FOUND)

            result = {
                "total_records": upload["total_parsed"],
                "written_records": upload["written_count"],
                "failed_records": upload["total_parsed"] - upload["written_count"],
                "duration_seconds": (
                    datetime.now(timezone.utc) - upload["started_at"]
                ).total_seconds(),
                "equipment_id": upload["equipment_id"],
                "tunnel_section_id": upload["tunnel_section_id"],
            }
            return result

    async def remove_upload(self, upload_id: str) -> None:
        async with self._lock:
            self._uploads.pop(upload_id, None)


binary_parser = BinaryTimeSeriesParser()
shard_manager = ShardUploadManager()
