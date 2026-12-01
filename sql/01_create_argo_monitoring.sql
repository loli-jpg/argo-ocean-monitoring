
-- ============================================================
-- ARGO OCEAN MONITORING
-- Database: argo_monitoring
-- PostgreSQL 17
-- Purpose: Physical database structure for PAS_UD
-- ============================================================

-- 1. CREATE SCHEMAS
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS processed;
CREATE SCHEMA IF NOT EXISTS mart;
CREATE SCHEMA IF NOT EXISTS monitoring;


-- ============================================================
-- 2. RAW LAYER: DATA SOURCES AND INGESTION BATCHES
-- ============================================================

CREATE TABLE IF NOT EXISTS raw.data_sources (
    source_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name VARCHAR(100) NOT NULL UNIQUE,
    source_type VARCHAR(50) NOT NULL,
    source_url TEXT,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS raw.ingestion_batches (
    batch_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id BIGINT REFERENCES raw.data_sources(source_id),
    file_name TEXT,
    file_path TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMPTZ,
    records_read BIGINT DEFAULT 0,
    records_loaded BIGINT DEFAULT 0,
    records_rejected BIGINT DEFAULT 0,
    batch_status VARCHAR(30) NOT NULL DEFAULT 'started',
    error_message TEXT
);


-- ============================================================
-- 3. PROCESSED LAYER: CLEAN MEASUREMENTS
-- ============================================================

CREATE TABLE IF NOT EXISTS processed.measurements (
    measurement_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- Profile information
    profile_id TEXT NOT NULL,
    basin INTEGER,
    measurement_time TIMESTAMPTZ,
    cycle_number INTEGER,
    profile_direction TEXT,
    longitude DOUBLE PRECISION,
    latitude DOUBLE PRECISION,

    -- Main oceanographic parameters
    pressure DOUBLE PRECISION,
    pressure_argoqc TEXT,
    salinity DOUBLE PRECISION,
    salinity_argoqc TEXT,
    temperature DOUBLE PRECISION,
    temperature_argoqc TEXT,

    -- Biogeochemical parameters
    bbp700 DOUBLE PRECISION,
    bbp700_argoqc TEXT,
    chla DOUBLE PRECISION,
    chla_argoqc TEXT,
    chla_fluorescence DOUBLE PRECISION,
    chla_fluorescence_argoqc TEXT,
    doxy DOUBLE PRECISION,
    doxy_argoqc TEXT,
    nitrate DOUBLE PRECISION,
    nitrate_argoqc TEXT,
    ph_in_situ_total DOUBLE PRECISION,
    ph_in_situ_total_argoqc TEXT,

    -- Secondary measurements
    salinity_sfile DOUBLE PRECISION,
    salinity_sfile_argoqc TEXT,
    temperature_sfile DOUBLE PRECISION,
    temperature_sfile_argoqc TEXT,
    bbp532 DOUBLE PRECISION,
    bbp532_argoqc TEXT,
    cp660 DOUBLE PRECISION,
    cp660_argoqc TEXT,
    cdom DOUBLE PRECISION,
    cdom_argoqc TEXT,
    down_irradiance380 DOUBLE PRECISION,
    down_irradiance380_argoqc TEXT,
    down_irradiance412 DOUBLE PRECISION,
    down_irradiance412_argoqc TEXT,
    down_irradiance490 DOUBLE PRECISION,
    down_irradiance490_argoqc TEXT,
    downwelling_par DOUBLE PRECISION,
    downwelling_par_argoqc TEXT,

    -- Data provenance
    source_type TEXT,
    source_url TEXT,
    dataset_source TEXT,

    -- Quality control
    valid_pressure BOOLEAN,
    valid_temperature BOOLEAN,
    valid_salinity BOOLEAN,
    pressure_qc_ok BOOLEAN,
    temperature_qc_ok BOOLEAN,
    salinity_qc_ok BOOLEAN,
    is_core_valid BOOLEAN,
    analysis_valid BOOLEAN,

    -- Technical metadata
    batch_id BIGINT REFERENCES raw.ingestion_batches(batch_id),
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- Prevent duplicate measurements during repeated imports.
-- The source dataset was previously checked for duplicates
-- by profile_id and pressure.
CREATE UNIQUE INDEX IF NOT EXISTS
    uq_measurements_profile_pressure
ON processed.measurements (profile_id, pressure)
WHERE profile_id IS NOT NULL AND pressure IS NOT NULL;


-- ============================================================
-- 4. PROCESSED LAYER: REJECTED MEASUREMENTS
-- ============================================================

CREATE TABLE IF NOT EXISTS processed.rejected_measurements (
    rejected_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id TEXT,
    basin INTEGER,
    measurement_time TIMESTAMPTZ,
    pressure DOUBLE PRECISION,
    salinity DOUBLE PRECISION,
    temperature DOUBLE PRECISION,
    pressure_argoqc TEXT,
    salinity_argoqc TEXT,
    temperature_argoqc TEXT,
    dataset_source TEXT,
    rejection_reason TEXT,
    original_record JSONB,
    batch_id BIGINT REFERENCES raw.ingestion_batches(batch_id),
    rejected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- ============================================================
-- 5. MART LAYER: DEPTH / BASIN / MONTH
-- ============================================================

CREATE TABLE IF NOT EXISTS mart.depth_basin_month (
    mart_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    basin INTEGER NOT NULL,
    month TEXT NOT NULL,
    depth_layer TEXT NOT NULL,
    measurement_count BIGINT,
    profile_count BIGINT,
    temperature_mean DOUBLE PRECISION,
    temperature_std DOUBLE PRECISION,
    temperature_min DOUBLE PRECISION,
    temperature_max DOUBLE PRECISION,
    salinity_mean DOUBLE PRECISION,
    salinity_std DOUBLE PRECISION,
    salinity_min DOUBLE PRECISION,
    salinity_max DOUBLE PRECISION,
    pressure_mean DOUBLE PRECISION,
    refreshed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (basin, month, depth_layer)
);


-- ============================================================
-- 6. MART LAYER: ANOMALIES
-- ============================================================

CREATE TABLE IF NOT EXISTS mart.measurement_anomalies (
    anomaly_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id TEXT NOT NULL,
    basin INTEGER,
    measurement_time TIMESTAMPTZ,
    pressure DOUBLE PRECISION,
    depth_layer TEXT,
    temperature_robust_z DOUBLE PRECISION,
    temperature_anomaly BOOLEAN,
    salinity_robust_z DOUBLE PRECISION,
    salinity_anomaly BOOLEAN,
    potential_anomaly BOOLEAN,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- ============================================================
-- 7. MART LAYER: PROFILE MONITORING
-- ============================================================

CREATE TABLE IF NOT EXISTS mart.profile_monitoring (
    monitoring_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    profile_id TEXT NOT NULL UNIQUE,
    basin INTEGER,
    dataset_source TEXT,
    total_measurements BIGINT,
    anomaly_measurements BIGINT,
    anomaly_share_pct DOUBLE PRECISION,
    monitoring_level TEXT,
    refreshed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- ============================================================
-- 8. MONITORING LAYER: PIPELINE RUNS
-- ============================================================

CREATE TABLE IF NOT EXISTS monitoring.pipeline_runs (
    run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pipeline_name VARCHAR(150) NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMPTZ,
    run_status VARCHAR(30) NOT NULL DEFAULT 'running',
    records_processed BIGINT DEFAULT 0,
    records_failed BIGINT DEFAULT 0,
    details TEXT
);


-- ============================================================
-- 9. MONITORING LAYER: QUALITY CHECKS
-- ============================================================

CREATE TABLE IF NOT EXISTS monitoring.quality_checks (
    check_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT REFERENCES monitoring.pipeline_runs(run_id),
    check_name VARCHAR(150) NOT NULL,
    check_description TEXT,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    check_status VARCHAR(30) NOT NULL,
    records_checked BIGINT DEFAULT 0,
    records_failed BIGINT DEFAULT 0,
    details TEXT
);


-- ============================================================
-- 10. MONITORING LAYER: PIPELINE ERRORS
-- ============================================================

CREATE TABLE IF NOT EXISTS monitoring.pipeline_errors (
    error_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT REFERENCES monitoring.pipeline_runs(run_id),
    error_time TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    error_stage VARCHAR(100),
    error_type VARCHAR(150),
    error_message TEXT,
    source_file TEXT
);


-- ============================================================
-- 11. INDEXES FOR DASHBOARDS AND ANALYTICS
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_measurements_profile
    ON processed.measurements(profile_id);

CREATE INDEX IF NOT EXISTS idx_measurements_time
    ON processed.measurements(measurement_time);

CREATE INDEX IF NOT EXISTS idx_measurements_basin
    ON processed.measurements(basin);

CREATE INDEX IF NOT EXISTS idx_measurements_source
    ON processed.measurements(dataset_source);

CREATE INDEX IF NOT EXISTS idx_anomalies_profile
    ON mart.measurement_anomalies(profile_id);

CREATE INDEX IF NOT EXISTS idx_anomalies_basin
    ON mart.measurement_anomalies(basin);

CREATE INDEX IF NOT EXISTS idx_monitoring_level
    ON mart.profile_monitoring(monitoring_level);

CREATE INDEX IF NOT EXISTS idx_ingestion_status
    ON raw.ingestion_batches(batch_status);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_status
    ON monitoring.pipeline_runs(run_status);


-- ============================================================
-- 12. REGISTER DATA SOURCES
-- ============================================================

INSERT INTO raw.data_sources
    (source_name, source_type, source_url, description)
VALUES
    (
        'Hugging Face ARGO Profiles',
        'static',
        'https://huggingface.co/datasets/Otter21/ARGO_Profiles',
        'Static Argo oceanographic profiles dataset'
    ),
    (
        'Argovis API',
        'operational',
        'https://argovis-api.colorado.edu/docs/',
        'Operational API for Argo oceanographic data'
    )
ON CONFLICT (source_name) DO NOTHING;


-- ============================================================
-- 13. DATABASE STRUCTURE CHECK
-- ============================================================

SELECT
    table_schema,
    table_name
FROM information_schema.tables
WHERE table_schema IN ('raw', 'processed', 'mart', 'monitoring')
  AND table_type = 'BASE TABLE'
ORDER BY table_schema, table_name;
SELECT *
FROM processed.measurements
WHERE measurement_time IS NULL
LIMIT 5;

WITH stats AS (
    SELECT
        COUNT(*) AS total,

        COUNT(*) FILTER (
            WHERE measurement_time IS NULL
        ) AS missing_dates,

        COUNT(*) FILTER (
            WHERE pressure IS NULL
        ) AS missing_pressure,

        COUNT(*) FILTER (
            WHERE temperature IS NULL
        ) AS missing_temperature,

        COUNT(*) FILTER (
            WHERE salinity IS NULL
        ) AS missing_salinity,

        COUNT(*) FILTER (
            WHERE pressure < 0 OR pressure > 6000
        ) AS pressure_range_errors,

        COUNT(*) FILTER (
            WHERE temperature < -2.5 OR temperature > 40
        ) AS temperature_range_errors,

        COUNT(*) FILTER (
            WHERE salinity < 0 OR salinity > 42
        ) AS salinity_range_errors,

        COUNT(*) FILTER (
            WHERE analysis_valid = TRUE
              AND (
                  valid_pressure IS DISTINCT FROM TRUE
                  OR valid_temperature IS DISTINCT FROM TRUE
                  OR valid_salinity IS DISTINCT FROM TRUE
              )
        ) AS flag_errors

    FROM processed.measurements
),

duplicates AS (
    SELECT COALESCE(SUM(cnt - 1), 0) AS duplicate_errors
    FROM (
        SELECT COUNT(*) AS cnt
        FROM processed.measurements
        GROUP BY profile_id, pressure
        HAVING COUNT(*) > 1
    ) d
),

checks AS (
    SELECT
        'missing_dates' AS check_name,
        'Проверка заполненности дат измерений' AS description,
        s.total AS checked,
        s.missing_dates AS failed
    FROM stats s

    UNION ALL

    SELECT
        'missing_pressure',
        'Проверка отсутствия пропусков давления',
        s.total,
        s.missing_pressure
    FROM stats s

    UNION ALL

    SELECT
        'missing_temperature',
        'Проверка отсутствия пропусков температуры',
        s.total,
        s.missing_temperature
    FROM stats s

    UNION ALL

    SELECT
        'missing_salinity',
        'Проверка отсутствия пропусков солёности',
        s.total,
        s.missing_salinity
    FROM stats s

    UNION ALL

    SELECT
        'pressure_range',
        'Проверка допустимого диапазона давления (0–6000 dbar)',
        s.total,
        s.pressure_range_errors
    FROM stats s

    UNION ALL

    SELECT
        'temperature_range',
        'Проверка контрольного диапазона температуры (-2.5–40 °C)',
        s.total,
        s.temperature_range_errors
    FROM stats s

    UNION ALL

    SELECT
        'salinity_range',
        'Проверка контрольного диапазона солёности (0–42 PSU)',
        s.total,
        s.salinity_range_errors
    FROM stats s

    UNION ALL

    SELECT
        'validity_flags_consistency',
        'Проверка согласованности признаков качества',
        s.total,
        s.flag_errors
    FROM stats s

    UNION ALL

    SELECT
        'profile_pressure_uniqueness',
        'Проверка уникальности сочетания профиля и давления',
        s.total,
        d.duplicate_errors
    FROM stats s
    CROSS JOIN duplicates d
)

INSERT INTO monitoring.quality_checks (
    run_id,
    check_name,
    check_description,
    checked_at,
    check_status,
    records_checked,
    records_failed,
    details
)
SELECT
    1,
    check_name,
    description,
    NOW(),
    CASE
        WHEN failed = 0 THEN 'passed'
        ELSE 'failed'
    END,
    checked,
    failed,
    FORMAT(
        'Проверено записей: %s. Обнаружено нарушений: %s.',
        checked,
        failed
    )
FROM checks;

SELECT
    check_id,
    check_name,
    check_status,
    records_checked,
    records_failed,
    checked_at
FROM monitoring.quality_checks
ORDER BY check_id;
