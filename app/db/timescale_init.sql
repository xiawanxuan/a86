CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS earth_pressure_ts (
    time TIMESTAMPTZ NOT NULL,
    equipment_id VARCHAR(64) NOT NULL,
    tunnel_section_id VARCHAR(64) NOT NULL,
    chainage DOUBLE PRECISION NOT NULL,
    channel_id SMALLINT NOT NULL,
    channel_name VARCHAR(16) NOT NULL,
    pressure_kpa DOUBLE PRECISION NOT NULL,
    theoretical_kpa DOUBLE PRECISION,
    deviation_ratio DOUBLE PRECISION,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    shard_id BIGINT
);

SELECT create_hypertable(
    'earth_pressure_ts',
    'time',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 hour'
);

CREATE INDEX IF NOT EXISTS idx_earth_pressure_equipment_time
    ON earth_pressure_ts (equipment_id, time DESC);

CREATE INDEX IF NOT EXISTS idx_earth_pressure_section_chainage
    ON earth_pressure_ts (tunnel_section_id, chainage);

CREATE INDEX IF NOT EXISTS idx_earth_pressure_shard
    ON earth_pressure_ts (shard_id);

CREATE TABLE IF NOT EXISTS tunneling_params_ts (
    time TIMESTAMPTZ NOT NULL,
    equipment_id VARCHAR(64) NOT NULL,
    tunnel_section_id VARCHAR(64) NOT NULL,
    chainage DOUBLE PRECISION NOT NULL,
    thrust_speed_mm_min DOUBLE PRECISION,
    cutter_torque_knm DOUBLE PRECISION,
    total_thrust_kn DOUBLE PRECISION,
    screw_speed_rpm DOUBLE PRECISION,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

SELECT create_hypertable(
    'tunneling_params_ts',
    'time',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 hour'
);

CREATE INDEX IF NOT EXISTS idx_tunneling_params_equipment_time
    ON tunneling_params_ts (equipment_id, time DESC);

CREATE TABLE IF NOT EXISTS disturbance_events (
    event_id BIGSERIAL PRIMARY KEY,
    equipment_id VARCHAR(64) NOT NULL,
    tunnel_section_id VARCHAR(64) NOT NULL,
    disturbance_type VARCHAR(16) NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    start_chainage DOUBLE PRECISION,
    end_chainage DOUBLE PRECISION,
    channel_id SMALLINT,
    max_pressure_kpa DOUBLE PRECISION,
    min_pressure_kpa DOUBLE PRECISION,
    avg_pressure_kpa DOUBLE PRECISION,
    avg_theoretical_kpa DOUBLE PRECISION,
    max_deviation_ratio DOUBLE PRECISION,
    severity_score DOUBLE PRECISION,
    duration_seconds DOUBLE PRECISION,
    raw_data_ref VARCHAR(128),
    analysis_status VARCHAR(16) NOT NULL DEFAULT 'COMPLETED',
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

SELECT create_hypertable(
    'disturbance_events',
    'start_time',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 day'
);

CREATE INDEX IF NOT EXISTS idx_disturbance_equipment_section
    ON disturbance_events (equipment_id, tunnel_section_id, start_time DESC);

CREATE INDEX IF NOT EXISTS idx_disturbance_type
    ON disturbance_events (disturbance_type, start_time DESC);

CREATE TABLE IF NOT EXISTS balance_analysis_results (
    analysis_id BIGSERIAL PRIMARY KEY,
    equipment_id VARCHAR(64) NOT NULL,
    tunnel_section_id VARCHAR(64) NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,
    start_chainage DOUBLE PRECISION,
    end_chainage DOUBLE PRECISION,
    channel_id SMALLINT NOT NULL,
    mean_pressure_kpa DOUBLE PRECISION,
    std_pressure_kpa DOUBLE PRECISION,
    mean_theoretical_kpa DOUBLE PRECISION,
    mean_deviation_ratio DOUBLE PRECISION,
    overpressure_count INTEGER DEFAULT 0,
    underpressure_count INTEGER DEFAULT 0,
    balance_index DOUBLE PRECISION,
    feature_vector JSONB,
    analysis_status VARCHAR(16) NOT NULL DEFAULT 'COMPLETED',
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

SELECT create_hypertable(
    'balance_analysis_results',
    'window_start',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 day'
);

CREATE TABLE IF NOT EXISTS failed_analysis_raw_data (
    failure_id BIGSERIAL PRIMARY KEY,
    equipment_id VARCHAR(64) NOT NULL,
    tunnel_section_id VARCHAR(64) NOT NULL,
    data_type VARCHAR(32) NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    raw_data_blob BYTEA,
    record_count INTEGER,
    error_message TEXT,
    error_code VARCHAR(32),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

SELECT create_hypertable(
    'failed_analysis_raw_data',
    'start_time',
    if_not_exists => TRUE,
    chunk_time_interval => INTERVAL '1 day'
);

CREATE INDEX IF NOT EXISTS idx_failed_equipment
    ON failed_analysis_raw_data (equipment_id, created_at DESC);

COMMENT ON TABLE earth_pressure_ts IS '土仓多路土压时序数据表';
COMMENT ON TABLE tunneling_params_ts IS '掘进参数时序数据表';
COMMENT ON TABLE disturbance_events IS '掘进扰动事件识别结果表';
COMMENT ON TABLE balance_analysis_results IS '土压平衡分析结果表';
COMMENT ON TABLE failed_analysis_raw_data IS '分析失败原始时序留存表';
