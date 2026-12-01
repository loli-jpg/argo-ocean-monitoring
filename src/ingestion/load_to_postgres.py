
import getpass
from datetime import datetime, timezone
from pathlib import Path
from src.quality.quality_monitor import run_quality_checks
import pandas as pd
from sqlalchemy import create_engine, MetaData, Table, select, text


# --------------------------------------------------
# 1. Настройки подключения
# --------------------------------------------------

DB_USER = "postgres"
DB_HOST = "localhost"
DB_PORT = "5432"
DB_NAME = "argo_monitoring"

CSV_PATH = Path("data/processed/argo_analysis_clean.csv")
CHUNK_SIZE = 1000


# --------------------------------------------------
# 2. Загрузка и подготовка CSV
# --------------------------------------------------

def log_pipeline_error(error):
    """Сохраняет сведения об ошибке загрузки в PostgreSQL."""
    from sqlalchemy import text

    try:
        engine = create_engine(db_url)

        with engine.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO monitoring.pipeline_errors (
                        error_time,
                        error_stage,
                        error_type,
                        error_message,
                        source_file
                    )
                    VALUES (
                        :error_time,
                        :error_stage,
                        :error_type,
                        :error_message,
                        :source_file
                    )
                """),
                {
                    "error_time": datetime.now(timezone.utc),
                    "error_stage": "data_ingestion",
                    "error_type": type(error).__name__,
                    "error_message": str(error)[:5000],
                    "source_file": str(CSV_PATH),
                }
            )

        engine.dispose()

    except Exception as log_error:
        print(f"Не удалось записать ошибку в журнал: {log_error}")

def prepare_data():
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"Файл не найден: {CSV_PATH}")

    df = pd.read_csv(CSV_PATH)

    print(f"Прочитано строк из CSV: {len(df)}")

    # В CSV timestamp соответствует measurement_time в БД
    df = df.rename(columns={"timestamp": "measurement_time"})


    df["measurement_time"] = pd.to_datetime(
        df["measurement_time"],
        format="mixed",
        errors="raise",
        utc=True
)

    return df


# --------------------------------------------------
# 3. Основная загрузка
# --------------------------------------------------

def main():
    password = getpass.getpass("Пароль PostgreSQL: ")

    from urllib.parse import quote_plus

    db_url = (
        f"postgresql+psycopg2://{DB_USER}:"
        f"{quote_plus(password)}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
    )

    engine = create_engine(db_url)

    try:
        df = prepare_data()

        metadata = MetaData()

        measurements = Table(
            "measurements",
            metadata,
            schema="processed",
            autoload_with=engine
        )

        batches = Table(
            "ingestion_batches",
            metadata,
            schema="raw",
            autoload_with=engine
        )

        pipeline_runs = Table(
            "pipeline_runs",
            metadata,
            schema="monitoring",
            autoload_with=engine
        )

        # Определяем допустимые столбцы для загрузки
        excluded = {
            "measurement_id",
            "batch_id",
            "loaded_at"
        }

        db_columns = {
            column.name
            for column in measurements.columns
            if column.name not in excluded
        }

        csv_columns = set(df.columns)

        missing = db_columns - csv_columns
        extra = csv_columns - db_columns

        if missing or extra:
            raise ValueError(
                f"Несовпадение структуры CSV и БД.\n"
                f"Отсутствуют в CSV: {sorted(missing)}\n"
                f"Лишние в CSV: {sorted(extra)}"
            )

        # Проверяем, не загружался ли этот файл ранее
        with engine.connect() as conn:
            existing = conn.execute(
                select(batches.c.batch_id).where(
                    batches.c.file_name == CSV_PATH.name,
                    batches.c.batch_status == "success"
                )
            ).first()

            if existing:
                print(
                    "Этот CSV уже был успешно загружен. "
                    f"ID пакета: {existing[0]}"
                )
                return

        print("Структура CSV соответствует таблице PostgreSQL.")
        print("Начинаем загрузку...")

        now = datetime.now(timezone.utc)

        # Одна транзакция: при ошибке загрузка откатится целиком
        with engine.begin() as conn:

            run_id = conn.execute(
                pipeline_runs.insert().values(
                    pipeline_name="argo_csv_initial_load",
                    started_at=now,
                    run_status="running",
                    details="Загрузка argo_analysis_clean.csv"
                ).returning(pipeline_runs.c.run_id)
            ).scalar_one()

            batch_id = conn.execute(
                batches.insert().values(
                    source_id=None,
                    file_name=CSV_PATH.name,
                    file_path=str(CSV_PATH),
                    started_at=now,
                    records_read=len(df),
                    records_loaded=0,
                    records_rejected=0,
                    batch_status="running"
                ).returning(batches.c.batch_id)
            ).scalar_one()

            loaded = 0

            for start in range(0, len(df), CHUNK_SIZE):
                chunk = df.iloc[start:start + CHUNK_SIZE].copy()

                chunk["batch_id"] = batch_id
                chunk["loaded_at"] = now

                # Преобразуем пропуски в SQL NULL
                chunk = chunk.astype(object).where(
                    pd.notna(chunk),
                    None
                )

                records = chunk.to_dict(orient="records")

                # Преобразуем типы NumPy/Pandas в обычные Python-типы
                for record in records:
                    for key, value in record.items():
                        if hasattr(value, "to_pydatetime"):
                            record[key] = value.to_pydatetime()
                        elif hasattr(value, "item"):
                            record[key] = value.item()

                conn.execute(measurements.insert(), records)

                loaded += len(records)

                print(f"Загружено: {loaded} / {len(df)}")

            finished = datetime.now(timezone.utc)

            conn.execute(
                batches.update()
                .where(batches.c.batch_id == batch_id)
                .values(
                    finished_at=finished,
                    records_loaded=loaded,
                    batch_status="success"
                )
            )

            conn.execute(
                pipeline_runs.update()
                .where(pipeline_runs.c.run_id == run_id)
                .values(
                    finished_at=finished,
                    run_status="success",
                    records_processed=loaded,
                    records_failed=0,
                    details=f"Успешно загружено {loaded} измерений"
                )
            )
        print("\nЗАПУСК ПРОВЕРОК КАЧЕСТВА...")

        quality_result = run_quality_checks(run_id)

        print("ПРОВЕРКИ КАЧЕСТВА ЗАВЕРШЕНЫ")
        print(f"Всего проверок: {quality_result['total_checks']}")
        print(f"Успешных: {quality_result['passed']}")
        print(f"С ошибками: {quality_result['failed']}")
        print(
            f"Проверено записей: "
            f"{quality_result['records_checked']}"
        )
        print("\nЗАГРУЗКА ЗАВЕРШЕНА")
        print(f"ID пакета: {batch_id}")
        print(f"ID запуска: {run_id}")
        print(f"Загружено измерений: {loaded}")

    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("\nОШИБКА ЗАГРУЗКИ:")
        print(error)
        log_pipeline_error(error)
