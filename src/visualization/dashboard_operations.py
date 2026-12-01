
import pandas as pd
import streamlit as st
import plotly.express as px
from sqlalchemy import text

from src.visualization.db_connection import get_engine


st.set_page_config(
    page_title="Операционный мониторинг Argo",
    page_icon="",
    layout="wide"
)

st.title("Операционный мониторинг системы Argo")
st.caption(
    "Контроль загрузки данных, выполнения конвейера "
    "и качества обработки"
)


# --------------------------------------------------
# 1. ПОДКЛЮЧЕНИЕ К БАЗЕ ДАННЫХ
# --------------------------------------------------

@st.cache_resource
def get_db_engine():
    return get_engine()


def read_query(query, params=None):
    engine = get_db_engine()
    with engine.connect() as conn:
        return pd.read_sql(
            text(query),
            conn,
            params=params or {}
        )


# --------------------------------------------------
# 2. ЗАГРУЗКА ДАННЫХ
# --------------------------------------------------

try:
    runs = read_query("""
        SELECT
            run_id,
            pipeline_name,
            started_at,
            finished_at,
            run_status,
            records_processed,
            records_failed,
            details
        FROM monitoring.pipeline_runs
        ORDER BY started_at DESC
    """)

    batches = read_query("""
        SELECT
            batch_id,
            file_name,
            started_at,
            finished_at,
            records_read,
            records_loaded,
            records_rejected,
            batch_status,
            error_message
        FROM raw.ingestion_batches
        ORDER BY started_at DESC
    """)


    quality = read_query("""
        SELECT
            check_id,
            run_id,
            check_name,
            check_description,
            checked_at,
            check_status,
            records_checked,
            records_failed,
            details
        FROM monitoring.quality_checks
        WHERE checked_at = (
            SELECT MAX(checked_at)
            FROM monitoring.quality_checks
        )
        ORDER BY checked_at DESC, check_id DESC
""")

    errors = read_query("""
        SELECT
            error_id,
            run_id,
            error_time,
            error_stage,
            error_type,
            error_message,
            source_file
        FROM monitoring.pipeline_errors
        ORDER BY error_time DESC
    """)

except Exception as error:
    st.error(f"Ошибка получения данных из PostgreSQL: {error}")
    st.stop()


# --------------------------------------------------
# 3. БОКОВАЯ ПАНЕЛЬ
# --------------------------------------------------

st.sidebar.header("Настройки")

if st.sidebar.button("Обновить данные", use_container_width=True):
    st.rerun()

st.sidebar.caption(
    "Данные загружаются непосредственно из PostgreSQL."
)


# --------------------------------------------------
# 4. ОСНОВНЫЕ ПОКАЗАТЕЛИ
# --------------------------------------------------

total_runs = len(runs)

successful_runs = (
    (runs["run_status"] == "success").sum()
    if not runs.empty else 0
)

failed_runs = (
    (runs["run_status"] == "failed").sum()
    if not runs.empty else 0
)

total_loaded = (
    batches["records_loaded"].fillna(0).sum()
    if not batches.empty else 0
)

total_rejected = read_query("""
    SELECT COUNT(*) AS total
    FROM processed.rejected_measurements
""").iloc[0]["total"]

total_valid = read_query("""
    SELECT COUNT(*) AS total
    FROM processed.measurements
""").iloc[0]["total"]

total_ingestion_errors = (
    batches["records_rejected"].fillna(0).sum()
    if not batches.empty else 0
)

total_errors = len(errors)
total_checks = len(quality)

st.subheader("Ключевые показатели системы")

col1, col2, col3, col4 = st.columns(4)

col1.metric("Всего запусков", f"{total_runs:,}".replace(",", " "))
col2.metric("Успешные запуски", f"{successful_runs:,}".replace(",", " "))
col3.metric("Ошибочные запуски", f"{failed_runs:,}".replace(",", " "))
col4.metric("Записей об ошибках", f"{total_errors:,}".replace(",", " "))

col5, col6, col7, col8 = st.columns(4)

col5.metric(
    "Всего загружено",
    f"{int(total_loaded):,}".replace(",", " ")
)

col6.metric(
    "Корректные измерения",
    f"{int(total_valid):,}".replace(",", " ")
)

col7.metric(
    "Отклонено по качеству",
    f"{int(total_rejected):,}".replace(",", " ")
)

col8.metric(
    "Ошибки загрузки",
    f"{int(total_ingestion_errors):,}".replace(",", " ")
)


# --------------------------------------------------
# 5. СТАТИСТИКА ЗАПУСКОВ
# --------------------------------------------------

st.divider()
st.subheader("История выполнения конвейера")

if not runs.empty:

    run_stats = (
        runs.groupby("run_status")
        .size()
        .reset_index(name="Количество")
    )

    fig_runs = px.pie(
        run_stats,
        names="run_status",
        values="Количество",
        title="Распределение запусков по статусам",
        hole=0.45
    )

    st.plotly_chart(fig_runs, use_container_width=True)

    runs_display = runs.copy()

    runs_display["started_at"] = pd.to_datetime(
        runs_display["started_at"]
    )

    runs_display["finished_at"] = pd.to_datetime(
        runs_display["finished_at"]
    )

    runs_display["duration_seconds"] = (
        runs_display["finished_at"]
        - runs_display["started_at"]
    ).dt.total_seconds()

    st.markdown("**Журнал запусков**")

    st.dataframe(
        runs_display[
            [
                "run_id",
                "pipeline_name",
                "started_at",
                "finished_at",
                "duration_seconds",
                "run_status",
                "records_processed",
                "records_failed"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )

else:
    st.info("История запусков пока отсутствует.")


# --------------------------------------------------
# 6. МОНИТОРИНГ ЗАГРУЗКИ ДАННЫХ
# --------------------------------------------------

st.divider()
st.subheader("Мониторинг пакетов загрузки")

if not batches.empty:

    batches_display = batches.copy()

    st.dataframe(
        batches_display[
            [
                "batch_id",
                "file_name",
                "started_at",
                "finished_at",
                "records_read",
                "records_loaded",
                "records_rejected",
                "batch_status"
            ]
        ],
        use_container_width=True,
        hide_index=True
    )

    batch_chart = batches[
        ["file_name", "records_read", "records_loaded"]
    ].melt(
        id_vars="file_name",
        var_name="Тип записей",
        value_name="Количество"
    )

    fig_batches = px.bar(
        batch_chart,
        x="file_name",
        y="Количество",
        color="Тип записей",
        barmode="group",
        title="Количество прочитанных и загруженных записей"
    )

    st.plotly_chart(fig_batches, use_container_width=True)

else:
    st.info("Пакеты загрузки отсутствуют.")


# --------------------------------------------------
# 7. КОНТРОЛЬ КАЧЕСТВА ДАННЫХ
# --------------------------------------------------

st.divider()
st.subheader("Контроль качества данных")

if not quality.empty:

    quality_stats = (
        quality.groupby("check_status")
        .size()
        .reset_index(name="Количество")
    )

    fig_quality = px.bar(
        quality_stats,
        x="check_status",
        y="Количество",
        title="Результаты проверок качества",
        labels={
            "check_status": "Статус проверки",
            "Количество": "Число проверок"
        }
    )

    st.plotly_chart(fig_quality, use_container_width=True)

    st.dataframe(
        quality,
        use_container_width=True,
        hide_index=True
    )

else:
    st.info(
        "Проверки качества пока не зарегистрированы "
        "в monitoring.quality_checks. "
        "Это не означает, что контроль качества не выполнялся."
    )


# --------------------------------------------------
# 8. ЖУРНАЛ ОШИБОК
# --------------------------------------------------

st.divider()
st.subheader("Журнал ошибок")

if not errors.empty:

    st.dataframe(
        errors,
        use_container_width=True,
        hide_index=True
    )

else:
    st.success("Зарегистрированных ошибок нет.")


# --------------------------------------------------
# 9. ИТОГОВЫЙ СТАТУС СИСТЕМЫ
# --------------------------------------------------

st.divider()
st.subheader("Состояние системы")

if not runs.empty:

    last_run = runs.iloc[0]

    if last_run["run_status"] == "success" and total_errors == 0:
        st.success(
            f"Последний зарегистрированный запуск завершился успешно. "
            f"Статус: {last_run['run_status']}."
        )

    elif last_run["run_status"] == "failed":
        st.error("Последний зарегистрированный запуск завершился ошибкой.")

    else:
        st.warning(
            f"Последний запуск: {last_run['run_status']}. "
            "Требуется дополнительная проверка."
        )

else:
    st.warning("В системе пока нет зарегистрированных запусков.")

st.caption(
    "Прогнозно-аналитическая система мониторинга состояния Мирового океана | Argo"
)
