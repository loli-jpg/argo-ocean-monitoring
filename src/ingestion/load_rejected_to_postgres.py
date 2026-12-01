
import getpass
import json
from pathlib import Path
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# ---------------------------------------------------------
# 1. Пути и подключение
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CSV_PATH = PROJECT_ROOT / "data" / "processed" / "argo_rejected_measurements.csv"

DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "argo_monitoring"
DB_USER = "postgres"


def make_json_safe(value):
    """Преобразование значений pandas/numpy в JSON-совместимый вид."""

    if value is None:
        return None

    if pd.isna(value):
        return None

    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()

    if hasattr(value, "item"):
        return make_json_safe(value.item())

    return value


def is_false(value):
    """Проверка булевого флага на False."""

    return str(value).strip().lower() in ("false", "0", "0.0")


def get_rejection_reason(row):
    """Формирование причин отклонения по флагам качества."""

    reasons = []

    # Проверки самих значений
    validity_checks = {
        "valid_pressure": "invalid_pressure",
        "valid_temperature": "invalid_temperature",
        "valid_salinity": "invalid_salinity",
    }

    for column, reason in validity_checks.items():
        if is_false(row[column]):
            reasons.append(reason)

    # Проверки QC
    qc_checks = {
        "pressure_qc_ok": "pressure_qc_failed",
        "temperature_qc_ok": "temperature_qc_failed",
        "salinity_qc_ok": "salinity_qc_failed",
    }

    for column, reason in qc_checks.items():
        if is_false(row[column]):
            reasons.append(reason)

    if not reasons:
        reasons.append("rejected_by_validation")

    return "; ".join(reasons)


def main():

    print("=" * 60)
    print("ЗАГРУЗКА ОТКЛОНЁННЫХ ИЗМЕРЕНИЙ В POSTGRESQL")
    print("=" * 60)

    if not CSV_PATH.exists():
        raise FileNotFoundError(f"Файл не найден: {CSV_PATH}")

    password = getpass.getpass("Пароль PostgreSQL: ")

    connection_url = URL.create(
        "postgresql+psycopg2",
        username=DB_USER,
        password=password,
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
    )

    engine = create_engine(connection_url)

    # -----------------------------------------------------
    # 2. Чтение CSV
    # -----------------------------------------------------

    df = pd.read_csv(CSV_PATH)

    records_read = len(df)

    print(f"\nПрочитано записей: {records_read:,}")

    required_columns = [
        "profile_id",
        "basin",
        "timestamp",
        "pressure",
        "salinity",
        "temperature",
        "pressure_argoqc",
        "salinity_argoqc",
        "temperature_argoqc",
        "dataset_source",
        "valid_pressure",
        "valid_temperature",
        "valid_salinity",
        "pressure_qc_ok",
        "temperature_qc_ok",
        "salinity_qc_ok",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in df.columns
    ]

    if missing_columns:
        raise ValueError(
            f"В CSV отсутствуют обязательные столбцы: {missing_columns}"
        )

    # Время измерения
    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        format="mixed",
        errors="coerce",
        utc=True
    )
    if df["timestamp"].isna().any():
        raise ValueError("В CSV обнаружены некорректные даты измерений.")

    # -----------------------------------------------------
    # 3. Формирование записей
    # -----------------------------------------------------

    records = []

    for row in df.to_dict(orient="records"):

        original_record = {
            key: make_json_safe(value)
            for key, value in row.items()
        }

        record = {
            "profile_id": make_json_safe(row["profile_id"]),
            "basin": make_json_safe(row["basin"]),
            "measurement_time": pd.to_datetime(
                row["timestamp"], utc=True
            ).to_pydatetime(),
            "pressure": make_json_safe(row["pressure"]),
            "salinity": make_json_safe(row["salinity"]),
            "temperature": make_json_safe(row["temperature"]),
            "pressure_argoqc": make_json_safe(row["pressure_argoqc"]),
            "salinity_argoqc": make_json_safe(row["salinity_argoqc"]),
            "temperature_argoqc": make_json_safe(row["temperature_argoqc"]),
            "dataset_source": make_json_safe(row["dataset_source"]),
            "rejection_reason": get_rejection_reason(row),
            "original_record": json.dumps(
                original_record,
                ensure_ascii=False
            ),
        }

        records.append(record)

    # -----------------------------------------------------
    # 4. SQL-запросы
    # -----------------------------------------------------

    insert_run = text("""
        INSERT INTO monitoring.pipeline_runs (
            pipeline_name,
            started_at,
            run_status,
            records_processed,
            records_failed,
            details
        )
        VALUES (
            :pipeline_name,
            CURRENT_TIMESTAMP,
            'running',
            0,
            0,
            :details
        )
        RETURNING run_id
    """)

    insert_batch = text("""
        INSERT INTO raw.ingestion_batches (
            source_id,
            file_name,
            file_path,
            started_at,
            records_read,
            records_loaded,
            records_rejected,
            batch_status
        )
        VALUES (
            NULL,
            :file_name,
            :file_path,
            CURRENT_TIMESTAMP,
            :records_read,
            0,
            0,
            'running'
        )
        RETURNING batch_id
    """)

    check_batch = text("""
        SELECT batch_id
        FROM raw.ingestion_batches
        WHERE file_name = :file_name
          AND batch_status = 'success'
        LIMIT 1
    """)

    insert_rejected = text("""
        INSERT INTO processed.rejected_measurements (
            profile_id,
            basin,
            measurement_time,
            pressure,
            salinity,
            temperature,
            pressure_argoqc,
            salinity_argoqc,
            temperature_argoqc,
            dataset_source,
            rejection_reason,
            original_record,
            batch_id
        )
        VALUES (
            :profile_id,
            :basin,
            :measurement_time,
            :pressure,
            :salinity,
            :temperature,
            :pressure_argoqc,
            :salinity_argoqc,
            :temperature_argoqc,
            :dataset_source,
            :rejection_reason,
            CAST(:original_record AS jsonb),
            :batch_id
        )
    """)

    update_batch = text("""
        UPDATE raw.ingestion_batches
        SET records_loaded = :loaded,
            records_rejected = :rejected,
            finished_at = CURRENT_TIMESTAMP,
            batch_status = 'success'
        WHERE batch_id = :batch_id
    """)

    update_run = text("""
        UPDATE monitoring.pipeline_runs
        SET finished_at = CURRENT_TIMESTAMP,
            run_status = 'success',
            records_processed = :processed,
            records_failed = 0,
            details = :details
        WHERE run_id = :run_id
    """)

    # -----------------------------------------------------
    # 5. Загрузка в PostgreSQL
    # -----------------------------------------------------

    with engine.begin() as connection:

        existing = connection.execute(
            check_batch,
            {"file_name": CSV_PATH.name}
        ).fetchone()

        if existing:
            print(
                "\nЭтот файл уже был успешно загружен."
                f"\nID предыдущего пакета: {existing.batch_id}"
            )
            return

        run_id = connection.execute(
            insert_run,
            {
                "pipeline_name": "load_rejected_measurements",
                "details": "Загрузка отклонённых измерений Argo"
            }
        ).scalar_one()

        batch_id = connection.execute(
            insert_batch,
            {
                "file_name": CSV_PATH.name,
                "file_path": str(CSV_PATH),
                "records_read": records_read
            }
        ).scalar_one()

        for start in range(0, len(records), 1000):

            chunk = records[start:start + 1000]

            for record in chunk:
                record["batch_id"] = batch_id

            connection.execute(insert_rejected, chunk)

            print(
                f"Загружено: {min(start + 1000, len(records)):,}"
                f" / {records_read:,}"
            )

        connection.execute(
            update_batch,
            {
                "loaded": records_read,
                "rejected": records_read,
                "batch_id": batch_id
            }
        )

        connection.execute(
            update_run,
            {
                "processed": records_read,
                "run_id": run_id,
                "details": (
                    f"Успешно сохранено {records_read} "
                    "отклонённых измерений"
                )
            }
        )

    engine.dispose()

    print("\n" + "=" * 60)
    print("ЗАГРУЗКА ЗАВЕРШЕНА УСПЕШНО")
    print("=" * 60)
    print(f"ID пакета: {batch_id}")
    print(f"ID запуска: {run_id}")
    print(f"Сохранено отклонённых измерений: {records_read:,}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("\nОШИБКА ЗАГРУЗКИ:")
        print(error)
