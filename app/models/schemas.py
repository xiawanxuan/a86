from datetime import datetime
from typing import List, Optional, Dict, Any, Literal
from pydantic import BaseModel, Field, field_validator


ChannelName = Literal["EP1", "EP2", "EP3", "EP4", "EP5", "EP6", "EP7", "EP8"]
DisturbanceType = Literal["OVERPRESSURE", "UNDERPRESSURE", "FLUCTUATION"]
AnalysisStatus = Literal["COMPLETED", "PARTIAL", "FAILED", "PENDING"]


class ApiResponse(BaseModel):
    code: int = Field(0, description="响应码，0表示成功")
    message: str = Field("success", description="响应消息")
    data: Optional[Any] = Field(None, description="响应数据")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="响应时间戳")
    trace_id: Optional[str] = Field(None, description="追踪ID")

    @classmethod
    def success(cls, data: Any = None, message: str = "success", trace_id: str = None):
        return cls(code=0, message=message, data=data, trace_id=trace_id)


class EarthPressureRecord(BaseModel):
    time: datetime = Field(..., description="采样时间(UTC)")
    equipment_id: str = Field(..., max_length=64, description="设备ID")
    tunnel_section_id: str = Field(..., max_length=64, description="标段ID")
    chainage: float = Field(..., ge=0, description="掘进里程(m)")
    channel_id: int = Field(..., ge=1, le=32, description="通道ID")
    channel_name: str = Field(..., max_length=16, description="通道名称")
    pressure_kpa: float = Field(..., description="土压值(kPa)")


class TunnelingParamsRecord(BaseModel):
    time: datetime = Field(..., description="采样时间(UTC)")
    equipment_id: str = Field(..., max_length=64, description="设备ID")
    tunnel_section_id: str = Field(..., max_length=64, description="标段ID")
    chainage: float = Field(..., ge=0, description="掘进里程(m)")
    thrust_speed_mm_min: Optional[float] = Field(None, ge=0, description="掘进速度(mm/min)")
    cutter_torque_knm: Optional[float] = Field(None, ge=0, description="刀盘扭矩(kN·m)")
    total_thrust_kn: Optional[float] = Field(None, ge=0, description="总推力(kN)")
    screw_speed_rpm: Optional[float] = Field(None, ge=0, description="螺旋机转速(rpm)")


class ShardUploadRequest(BaseModel):
    equipment_id: str = Field(..., max_length=64, description="设备ID")
    tunnel_section_id: str = Field(..., max_length=64, description="标段ID")
    shard_id: int = Field(..., ge=0, description="分片序号")
    total_shards: int = Field(..., ge=1, description="总分片数")
    upload_id: str = Field(..., max_length=128, description="上传任务唯一ID")
    checksum: str = Field(..., max_length=64, description="分片MD5校验和")
    data_type: Literal["earth_pressure", "tunneling_params"] = Field(
        ..., description="数据类型"
    )
    channel_count: int = Field(8, ge=1, le=32, description="通道数量")


class ShardUploadResponse(BaseModel):
    upload_id: str = Field(..., description="上传任务ID")
    shard_id: int = Field(..., description="已接收分片序号")
    total_shards: int = Field(..., description="总分片数")
    received_records: int = Field(..., description="已解析记录数")
    written_records: int = Field(..., description="已写入记录数")
    all_completed: bool = Field(..., description="是否所有分片已完成")
    next_shard_required: Optional[int] = Field(None, description="下一分片序号(如有)")


class UploadCompleteRequest(BaseModel):
    upload_id: str = Field(..., max_length=128, description="上传任务ID")
    final_checksum: str = Field(..., max_length=64, description="完整文件校验和")


class UploadCompleteResponse(BaseModel):
    upload_id: str = Field(..., description="上传任务ID")
    status: Literal["SUCCESS", "PARTIAL", "FAILED"] = Field(..., description="上传状态")
    total_records: int = Field(..., description="总记录数")
    total_written: int = Field(..., description="成功写入数")
    failed_records: int = Field(..., description="失败记录数")
    duration_seconds: float = Field(..., description="处理耗时(s)")


class AnalysisRequest(BaseModel):
    equipment_id: str = Field(..., max_length=64, description="设备ID")
    tunnel_section_id: str = Field(..., max_length=64, description="标段ID")
    start_time: datetime = Field(..., description="分析开始时间")
    end_time: datetime = Field(..., description="分析结束时间")
    channel_ids: Optional[List[int]] = Field(None, description="指定通道ID，为空则全部分析")
    save_failed_raw: bool = Field(True, description="分析失败时留存原始数据")

    @field_validator("end_time")
    @classmethod
    def end_after_start(cls, v: datetime, info):
        if "start_time" in info.data and v <= info.data["start_time"]:
            raise ValueError("end_time must be after start_time")
        return v


class DisturbanceEventSchema(BaseModel):
    event_id: Optional[int] = Field(None, description="事件ID")
    equipment_id: str = Field(..., description="设备ID")
    tunnel_section_id: str = Field(..., description="标段ID")
    disturbance_type: DisturbanceType = Field(..., description="扰动类型")
    start_time: datetime = Field(..., description="开始时间")
    end_time: datetime = Field(..., description="结束时间")
    start_chainage: Optional[float] = Field(None, description="开始里程(m)")
    end_chainage: Optional[float] = Field(None, description="结束里程(m)")
    channel_id: Optional[int] = Field(None, description="通道ID")
    max_pressure_kpa: Optional[float] = Field(None, description="最大土压(kPa)")
    min_pressure_kpa: Optional[float] = Field(None, description="最小土压(kPa)")
    avg_pressure_kpa: Optional[float] = Field(None, description="平均土压(kPa)")
    avg_theoretical_kpa: Optional[float] = Field(None, description="平均理论土压(kPa)")
    max_deviation_ratio: Optional[float] = Field(None, description="最大偏差率")
    severity_score: Optional[float] = Field(None, description="严重程度评分(0-1)")
    duration_seconds: Optional[float] = Field(None, description="持续时长(s)")
    raw_pressures: Optional[List[float]] = Field(None, description="原始土压时序(kPa)，回调推送可选携带")
    raw_timestamps: Optional[List[datetime]] = Field(None, description="原始时间戳序列，回调推送可选携带")
    raw_theoreticals: Optional[List[float]] = Field(None, description="原始理论土压序列(kPa)，回调推送可选携带")


class BalanceAnalysisResultSchema(BaseModel):
    analysis_id: Optional[int] = Field(None, description="分析ID")
    equipment_id: str = Field(..., description="设备ID")
    tunnel_section_id: str = Field(..., description="标段ID")
    window_start: datetime = Field(..., description="窗口开始时间")
    window_end: datetime = Field(..., description="窗口结束时间")
    start_chainage: Optional[float] = Field(None, description="开始里程(m)")
    end_chainage: Optional[float] = Field(None, description="结束里程(m)")
    channel_id: int = Field(..., description="通道ID")
    mean_pressure_kpa: Optional[float] = Field(None, description="平均土压(kPa)")
    std_pressure_kpa: Optional[float] = Field(None, description="土压标准差(kPa)")
    mean_theoretical_kpa: Optional[float] = Field(None, description="平均理论土压(kPa)")
    mean_deviation_ratio: Optional[float] = Field(None, description="平均偏差率")
    overpressure_count: int = Field(0, description="超压样本数")
    underpressure_count: int = Field(0, description="欠压样本数")
    balance_index: Optional[float] = Field(None, description="土压平衡指数(0-1)")
    feature_vector: Optional[Dict[str, float]] = Field(None, description="特征向量")


class AnalysisResponse(BaseModel):
    equipment_id: str = Field(..., description="设备ID")
    tunnel_section_id: str = Field(..., description="标段ID")
    analysis_start: datetime = Field(..., description="分析开始时间")
    analysis_end: datetime = Field(..., description="分析结束时间")
    status: AnalysisStatus = Field(..., description="分析状态")
    disturbance_events: List[DisturbanceEventSchema] = Field(
        default_factory=list, description="识别到的扰动事件列表"
    )
    balance_results: List[BalanceAnalysisResultSchema] = Field(
        default_factory=list, description="土压平衡分析结果列表"
    )
    analyzed_records: int = Field(0, description="分析的记录总数")
    processed_channels: int = Field(0, description="已处理的通道数")
    error_message: Optional[str] = Field(None, description="错误信息")
    raw_data_saved: bool = Field(False, description="是否已留存失败原始数据")
    raw_data_ref: Optional[str] = Field(None, description="留存原始数据引用ID")


class QueryRequest(BaseModel):
    tunnel_section_id: Optional[str] = Field(None, description="标段ID")
    equipment_id: Optional[str] = Field(None, description="设备ID")
    start_chainage: Optional[float] = Field(None, ge=0, description="起始里程(m)")
    end_chainage: Optional[float] = Field(None, ge=0, description="结束里程(m)")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    channel_ids: Optional[List[int]] = Field(None, description="通道ID列表")
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(1000, ge=1, le=10000, description="每页条数")


class EarthPressureQueryItem(BaseModel):
    time: datetime = Field(..., description="采样时间")
    chainage: float = Field(..., description="掘进里程(m)")
    channel_id: int = Field(..., description="通道ID")
    channel_name: str = Field(..., description="通道名称")
    pressure_kpa: float = Field(..., description="实测土压(kPa)")
    theoretical_kpa: Optional[float] = Field(None, description="理论平衡土压(kPa)")
    deviation_ratio: Optional[float] = Field(None, description="偏差率")


class PaginatedResponse(BaseModel):
    items: List[Any] = Field(..., description="数据列表")
    total: int = Field(..., description="总条数")
    page: int = Field(..., description="当前页码")
    page_size: int = Field(..., description="每页条数")
    has_more: bool = Field(..., description="是否有更多")


class DisturbanceQueryRequest(BaseModel):
    tunnel_section_id: Optional[str] = Field(None, description="标段ID")
    equipment_id: Optional[str] = Field(None, description="设备ID")
    start_time: Optional[datetime] = Field(None, description="开始时间")
    end_time: Optional[datetime] = Field(None, description="结束时间")
    disturbance_type: Optional[DisturbanceType] = Field(None, description="扰动类型")
    min_severity: Optional[float] = Field(None, ge=0, le=1, description="最小严重程度")
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(100, ge=1, le=1000, description="每页条数")


class SectionInfoSchema(BaseModel):
    section_id: str = Field(..., description="标段ID")
    section_name: str = Field(..., description="标段名称")
    project_id: str = Field(..., description="项目ID")
    project_name: str = Field(..., description="项目名称")
    start_chainage: float = Field(..., description="起始里程(m)")
    end_chainage: float = Field(..., description="结束里程(m)")
    soil_type: Optional[str] = Field(None, description="地质类型")
    average_depth: Optional[float] = Field(None, description="平均埋深(m)")
    soil_unit_weight: Optional[float] = Field(None, description="土体重度")
    lateral_pressure_coeff: Optional[float] = Field(None, description="侧压力系数")


class EquipmentInfoSchema(BaseModel):
    equipment_id: str = Field(..., description="设备ID")
    equipment_name: str = Field(..., description="设备名称")
    equipment_model: Optional[str] = Field(None, description="设备型号")
    diameter: float = Field(..., description="盾构直径(m)")
    current_section_id: Optional[str] = Field(None, description="当前标段ID")
    status: str = Field(..., description="设备状态")
    earth_pressure_channel_count: int = Field(..., description="土压通道数")


class StatsSummarySchema(BaseModel):
    equipment_id: str = Field(..., description="设备ID")
    tunnel_section_id: str = Field(..., description="标段ID")
    time_span_start: datetime = Field(..., description="统计时段开始")
    time_span_end: datetime = Field(..., description="统计时段结束")
    chainage_span_start: float = Field(..., description="统计里程范围开始")
    chainage_span_end: float = Field(..., description="统计里程范围结束")
    total_records: int = Field(..., description="总记录数")
    total_disturbances: int = Field(..., description="总扰动事件数")
    overpressure_count: int = Field(..., description="超压事件数")
    underpressure_count: int = Field(..., description="欠压事件数")
    avg_balance_index: Optional[float] = Field(None, description="平均平衡指数")
    per_channel_stats: Dict[str, Dict[str, float]] = Field(
        default_factory=dict, description="各通道统计"
    )
