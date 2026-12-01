
from pathlib import Path
import getpass

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# ============================================================
# НАСТРОЙКИ
# ============================================================

ROOT = Path(__file__).resolve().parents[2]

DEPTH_FILE = ROOT / "data/mart/ocean_depth_basin_month_mart_clean.csv"
ANOMALIES_FILE = ROOT / "data/mart/potential_ocean_anomalies.csv"
PROFILE_FILE = ROOT / "data/mart/ocean_profile_monitoring.csv"

DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "argo_monitoring"
DB_USER = "postgres"


def load_csv(path):
    if not path.exists():
        raise FileNotFoundError(f"Файл не найден: {path}")

    return pd.read_csv(path)


def prepare_data():
    print("\nЧТЕНИЕ АНАЛИТИЧЕСКИХ ФАЙЛОВ")

    depth = load_csv(DEPTH_FILE)
    anomalies = load_csv(ANOMALIES_FILE)
    profiles = load_csv(PROFILE_FILE)

    print(f"Глубины и бассейны: {len(depth):,}")
    print(f"Потенциальные аномалии: {len(anomalies):,}")
    print(f"Мониторинг профилей: {len(profiles):,}")

    # --------------------------------------------------------
    # 1. ВИТРИНА ГЛУБИН, БАССЕЙНОВ И МЕСЯЦЕВ
    # --------------------------------------------------------

    depth_columns = [
        "basin",
        "month",
        "depth_layer",
        "measurement_count",
        "profile_count",
        "temperature_mean",
        "temperature_std",
        "temperature_min",
        "temperature_max",
        "salinity_mean",
        "salinity_std",
        "salinity_min",
        "salinity_max",
        "pressure_mean",
    ]

    depth = depth[depth_columns].copy()

    # --------------------------------------------------------
    # 2. ВИТРИНА АНОМАЛИЙ
    # --------------------------------------------------------

    anomalies["timestamp"] = pd.to_datetime(
        anomalies["timestamp"],
        format="mixed",
        errors="coerce",
        utc=True,
    )

    anomalies["potential_anomaly"] = (
        anomalies["potential_anomaly"].astype("boolean")
    )

    # Сохраняем только измерения, отмеченные как аномальные.
    anomalies = anomalies[
        anomalies["potential_anomaly"].fillna(False)
    ].copy()

    anomaly_columns = [
        "profile_id",
        "basin",
        "timestamp",
        "pressure",
        "depth_layer",
        "temperature_robust_z",
        "temperature_anomaly",
        "salinity_robust_z",
        "salinity_anomaly",
        "potential_anomaly",
    ]

    anomalies = anomalies[anomaly_columns].copy()

    anomalies = anomalies.rename(
        columns={"timestamp": "measurement_time"}
    )

    # --------------------------------------------------------
    # 3. ВИТРИНА МОНИТОРИНГА ПРОФИЛЕЙ
    # --------------------------------------------------------

    profile_columns = [
        "profile_id",
        "basin",
        "dataset_source",
        "total_measurements",
        "anomaly_measurements",
        "anomaly_share_pct",
        "monitoring_level",
    ]

    profiles = profiles[profile_columns].copy()

    # --------------------------------------------------------
    # ДАТЫ ОБНОВЛЕНИЯ
    # --------------------------------------------------------

    now = pd.Timestamp.now(tz="UTC")

    depth["refreshed_at"] = now
    anomalies["detected_at"] = now
    profiles["refreshed_at"] = now

    return depth, anomalies, profiles


def main():
    print("=" * 60)
    print("ЗАГРУЗКА АНАЛИТИЧЕСКИХ ВИТРИН В POSTGRESQL")
    print("=" * 60)

    password = getpass.getpass("Пароль PostgreSQL: ")

    url = URL.create(
        "postgresql+psycopg2",
        username=DB_USER,
        password=password,
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME,
    )

    engine = create_engine(url)

    try:
        # Проверяем подключение.
        with engine.connect() as conn:
            version = conn.execute(
                text("SELECT version()")
            ).scalar()

            print("\nПодключение успешно.")
            print(version.split(",")[0])

        depth, anomalies, profiles = prepare_data()

        # Все три витрины загружаются в одной транзакции.
        with engine.begin() as conn:

            tables = [
                "depth_basin_month",
                "measurement_anomalies",
                "profile_monitoring",
            ]

            # Не допускаем случайную повторную загрузку.
            for table in tables:
                count = conn.execute(
                    text(f"SELECT COUNT(*) FROM mart.{table}")
                ).scalar()

                if count > 0:
                    raise RuntimeError(
                        f"Витрина mart.{table} уже содержит "
                        f"{count} записей. Загрузка отменена."
                    )

            print("\nНАЧАЛО ЗАГРУЗКИ")

            depth.to_sql(
                "depth_basin_month",
                conn,
                schema="mart",
                if_exists="append",
                index=False,
                chunksize=500,
                method="multi",
            )
            print(f"Загружено записей по глубинам: {len(depth):,}")

            anomalies.to_sql(
                "measurement_anomalies",
                conn,
                schema="mart",
                if_exists="append",
                index=False,
                chunksize=500,
                method="multi",
            )
            print(f"Загружено аномалий: {len(anomalies):,}")

            profiles.to_sql(
                "profile_monitoring",
                conn,
                schema="mart",
                if_exists="append",
                index=False,
                chunksize=500,
                method="multi",
            )
            print(f"Загружено профилей: {len(profiles):,}")

        print("\n" + "=" * 60)
        print("ЗАГРУЗКА АНАЛИТИЧЕСКИХ ВИТРИН ЗАВЕРШЕНА УСПЕШНО")
        print("=" * 60)

    except Exception as error:
        print("\nОШИБКА ЗАГРУЗКИ:")
        print(error)

    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
