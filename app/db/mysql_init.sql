CREATE TABLE IF NOT EXISTS tunnel_section (
    section_id VARCHAR(64) PRIMARY KEY COMMENT '隧道标段ID',
    section_name VARCHAR(128) NOT NULL COMMENT '标段名称',
    project_id VARCHAR(64) NOT NULL COMMENT '项目ID',
    project_name VARCHAR(128) NOT NULL COMMENT '项目名称',
    line_id VARCHAR(64) COMMENT '线路ID',
    line_name VARCHAR(128) COMMENT '线路名称',
    start_chainage DOUBLE PRECISION NOT NULL COMMENT '起始里程(m)',
    end_chainage DOUBLE PRECISION NOT NULL COMMENT '结束里程(m)',
    soil_type VARCHAR(64) COMMENT '地质类型',
    average_depth DOUBLE PRECISION COMMENT '平均埋深(m)',
    soil_unit_weight DOUBLE PRECISION COMMENT '土体重度(kN/m³)',
    lateral_pressure_coeff DOUBLE PRECISION COMMENT '侧压力系数',
    contractor VARCHAR(128) COMMENT '施工单位',
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE' COMMENT '状态',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_project (project_id),
    INDEX idx_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='隧道标段台账表';

CREATE TABLE IF NOT EXISTS shield_equipment (
    equipment_id VARCHAR(64) PRIMARY KEY COMMENT '盾构设备ID',
    equipment_name VARCHAR(128) NOT NULL COMMENT '设备名称',
    equipment_model VARCHAR(64) COMMENT '设备型号',
    manufacturer VARCHAR(128) COMMENT '制造厂商',
    diameter DOUBLE PRECISION NOT NULL COMMENT '盾构直径(m)',
    cutterhead_motor_power DOUBLE PRECISION COMMENT '刀盘电机功率(kW)',
    max_thrust DOUBLE PRECISION COMMENT '最大推力(kN)',
    max_torque DOUBLE PRECISION COMMENT '最大扭矩(kN·m)',
    earth_pressure_channel_count INT NOT NULL DEFAULT 8 COMMENT '土压传感器通道数',
    current_section_id VARCHAR(64) COMMENT '当前施工标段ID',
    status VARCHAR(16) NOT NULL DEFAULT 'IDLE' COMMENT '状态:IDLE/WORKING/MAINTENANCE',
    last_maintenance_date DATE COMMENT '上次维护日期',
    installed_at DATETIME COMMENT '投用时间',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_status (status),
    INDEX idx_section (current_section_id),
    FOREIGN KEY (current_section_id) REFERENCES tunnel_section(section_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='盾构设备台账表';

CREATE TABLE IF NOT EXISTS pressure_sensor_config (
    config_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    equipment_id VARCHAR(64) NOT NULL COMMENT '盾构设备ID',
    channel_id SMALLINT NOT NULL COMMENT '通道ID',
    channel_name VARCHAR(32) NOT NULL COMMENT '通道名称',
    sensor_position VARCHAR(64) COMMENT '安装位置',
    min_measurable DOUBLE PRECISION NOT NULL COMMENT '最小测量值(kPa)',
    max_measurable DOUBLE PRECISION NOT NULL COMMENT '最大测量值(kPa)',
    calibration_date DATE COMMENT '校准日期',
    is_active TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_equipment_channel (equipment_id, channel_id),
    FOREIGN KEY (equipment_id) REFERENCES shield_equipment(equipment_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='土压传感器配置表';

CREATE TABLE IF NOT EXISTS construction_record (
    record_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    section_id VARCHAR(64) NOT NULL COMMENT '标段ID',
    equipment_id VARCHAR(64) NOT NULL COMMENT '设备ID',
    shift_date DATE NOT NULL COMMENT '班次日期',
    shift_type VARCHAR(16) NOT NULL COMMENT '班次类型:DAY/NIGHT',
    start_chainage DOUBLE PRECISION NOT NULL COMMENT '当班起始里程(m)',
    end_chainage DOUBLE PRECISION NOT NULL COMMENT '当班结束里程(m)',
    advance_distance DOUBLE PRECISION NOT NULL COMMENT '掘进进尺(m)',
    operating_hours DOUBLE PRECISION COMMENT '作业时长(h)',
    ring_count INTEGER COMMENT '完成环数',
    operator_in_charge VARCHAR(64) COMMENT '当班负责人',
    remarks TEXT COMMENT '备注',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_section_equipment_shift (section_id, equipment_id, shift_date, shift_type),
    INDEX idx_equipment_date (equipment_id, shift_date DESC),
    FOREIGN KEY (section_id) REFERENCES tunnel_section(section_id),
    FOREIGN KEY (equipment_id) REFERENCES shield_equipment(equipment_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='施工记录台账表';

INSERT IGNORE INTO tunnel_section (
    section_id, section_name, project_id, project_name,
    start_chainage, end_chainage, soil_type, average_depth,
    soil_unit_weight, lateral_pressure_coeff, status
) VALUES
('SEC001', '示范标段1号盾构区间', 'PROJ001', '城市轨道交通3号线一期',
 0.0, 1200.0, '粉质黏土', 18.5, 18.0, 0.5, 'ACTIVE'),
('SEC002', '示范标段2号盾构区间', 'PROJ001', '城市轨道交通3号线一期',
 0.0, 950.0, '砂质粉土', 22.0, 19.5, 0.45, 'ACTIVE');

INSERT IGNORE INTO shield_equipment (
    equipment_id, equipment_name, equipment_model, manufacturer,
    diameter, max_thrust, max_torque, earth_pressure_channel_count,
    current_section_id, status
) VALUES
('SHD001', '中铁装备1号盾构机', 'CTE6480H', '中铁工程装备集团',
 6.48, 42000.0, 8500.0, 8, 'SEC001', 'WORKING'),
('SHD002', '铁建重工2号盾构机', 'ZTE6250', '铁建重工集团',
 6.25, 38000.0, 7200.0, 6, 'SEC002', 'IDLE');

INSERT IGNORE INTO pressure_sensor_config (
    equipment_id, channel_id, channel_name, sensor_position,
    min_measurable, max_measurable, is_active
) VALUES
('SHD001', 1, 'EP1', '土仓左上', -50.0, 400.0, 1),
('SHD001', 2, 'EP2', '土仓右上', -50.0, 400.0, 1),
('SHD001', 3, 'EP3', '土仓左中', -50.0, 400.0, 1),
('SHD001', 4, 'EP4', '土仓右中', -50.0, 400.0, 1),
('SHD001', 5, 'EP5', '土仓左下', -50.0, 400.0, 1),
('SHD001', 6, 'EP6', '土仓右下', -50.0, 400.0, 1),
('SHD001', 7, 'EP7', '土仓中心上', -50.0, 400.0, 1),
('SHD001', 8, 'EP8', '土仓中心下', -50.0, 400.0, 1);
