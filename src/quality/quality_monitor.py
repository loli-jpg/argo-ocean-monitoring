
from sqlalchemy import text

from src.visualization.db_connection import get_engine


def run_quality_checks(run_id: int) -> dict:
    """
    Выполняет проверки качества данных в processed.measurements
    и сохраняет результаты в monitoring.quality_checks.

    Возвращает сводную статистику проверок.
    """

    checks_query = text("""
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
                'Проверка диапазона давления (0–6000 dbar)',
                s.total,
                s.pressure_range_errors
            FROM stats s

            UNION ALL

            SELECT
                'temperature_range',
                'Проверка диапазона температуры (-2.5–40 °C)',
                s.total,
                s.temperature_range_errors
            FROM stats s

            UNION ALL

            SELECT
                'salinity_range',
                'Проверка диапазона солёности (0–42 PSU)',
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
                'Проверка уникальности профиля и давления',
                s.total,
                d.duplicate_errors
            FROM stats s
            CROSS JOIN duplicates d
        )

        SELECT *
        FROM checks
        ORDER BY check_name
    """)

    insert_query = text("""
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
        VALUES (
            :run_id,
            :check_name,
            :description,
            NOW(),
            :status,
            :checked,
            :failed,
            :details
        )
    """)

    engine = get_engine()

    try:
        with engine.begin() as connection:

            results = connection.execute(
                checks_query
            ).mappings().all()

            for result in results:

                status = (
                    "passed"
                    if result["failed"] == 0
                    else "failed"
                )

                details = (
                    f"Проверено записей: {result['checked']}. "
                    f"Обнаружено нарушений: {result['failed']}."
                )

                connection.execute(
                    insert_query,
                    {
                        "run_id": run_id,
                        "check_name": result["check_name"],
                        "description": result["description"],
                        "status": status,
                        "checked": result["checked"],
                        "failed": result["failed"],
                        "details": details,
                    }
                )

        passed = sum(
            1 for result in results
            if result["failed"] == 0
        )

        failed = len(results) - passed

        return {
            "total_checks": len(results),
            "passed": passed,
            "failed": failed,
            "records_checked": (
                results[0]["checked"] if results else 0
            )
        }

    except Exception as error:
        raise RuntimeError(
            f"Ошибка выполнения проверок качества: {error}"
        ) from error

    finally:
        engine.dispose()
