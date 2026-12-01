
import sys
from pathlib import Path
from datetime import datetime, time, timedelta
import json
import joblib
import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text

# Добавляем корень проекта в путь импорта
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.visualization.db_connection import get_engine


# --------------------------------------------------
# Настройки страницы
# --------------------------------------------------

st.set_page_config(
    page_title="Ocean Monitoring — предметный дашборд",
    page_icon="",
    layout="wide",
)

st.title("Мониторинг состояния Мирового океана")
st.caption(
    "Предметный аналитический дашборд на основе данных программы Argo"
)

engine = get_engine()


# --------------------------------------------------
# Функции получения данных
# --------------------------------------------------

@st.cache_data(ttl=300)
def get_filter_values():
    query = text("""
        SELECT
            MIN(measurement_time)::date AS min_date,
            MAX(measurement_time)::date AS max_date
        FROM processed.measurements
        WHERE analysis_valid = TRUE
    """)

    with engine.connect() as conn:
        dates = pd.read_sql(query, conn)

    basin_query = text("""
        SELECT DISTINCT basin
        FROM processed.measurements
        WHERE basin IS NOT NULL
        ORDER BY basin
    """)

    with engine.connect() as conn:
        basins = pd.read_sql(basin_query, conn)

    return dates.iloc[0], basins["basin"].tolist()


def read_query(query, params):
    with engine.connect() as conn:
        return pd.read_sql(text(query), conn, params=params)


# --------------------------------------------------
# Фильтры
# --------------------------------------------------

date_info, basin_values = get_filter_values()

if pd.isna(date_info["min_date"]):
    st.error("В таблице measurements нет корректных данных.")
    st.stop()

min_date = date_info["min_date"]
max_date = date_info["max_date"]

st.sidebar.header("Фильтры")

selected_basin = st.sidebar.selectbox(
    "Океанический бассейн",
    options=["Все бассейны"] + basin_values,
)

date_range = st.sidebar.date_input(
    "Период измерений",
    value=(min_date, max_date),
    min_value=min_date,
    max_value=max_date,
)

if isinstance(date_range, tuple) and len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date = date_range
    end_date = date_range

if start_date > end_date:
    st.error("Начальная дата не может быть позже конечной.")
    st.stop()

basin_filter = None if selected_basin == "Все бассейны" else selected_basin

params = {
    "basin": basin_filter,
    "start_date": datetime.combine(start_date, time.min),
    "end_date": datetime.combine(
        end_date + timedelta(days=1), time.min
    ),
}


# --------------------------------------------------
# Общие показатели
# --------------------------------------------------

base_condition = """
    analysis_valid = TRUE
    AND measurement_time >= :start_date
    AND measurement_time < :end_date
    AND (:basin IS NULL OR basin = :basin)
"""

kpi_query = f"""
    SELECT
        COUNT(*) AS measurements,
        COUNT(DISTINCT profile_id) AS profiles,
        AVG(temperature) AS avg_temperature,
        AVG(salinity) AS avg_salinity
    FROM processed.measurements
    WHERE {base_condition}
"""

kpi = read_query(kpi_query, params).iloc[0]

anomaly_query = """
    SELECT COUNT(*) AS anomaly_count
    FROM mart.measurement_anomalies
    WHERE measurement_time >= :start_date
      AND measurement_time < :end_date
      AND (:basin IS NULL OR basin = :basin)
      AND potential_anomaly = TRUE
"""

anomaly_count = read_query(anomaly_query, params).iloc[0]["anomaly_count"]

measurement_count = int(kpi["measurements"])
profile_count = int(kpi["profiles"])
anomaly_count = int(anomaly_count)

anomaly_share = (
    anomaly_count / measurement_count * 100
    if measurement_count > 0 else 0
)

st.subheader("Основные показатели")

col1, col2, col3, col4 = st.columns(4)

col1.metric("Измерения", f"{measurement_count:,}".replace(",", " "))
col2.metric("Профили Argo", f"{profile_count:,}".replace(",", " "))
col3.metric("Потенциальные аномалии", f"{anomaly_count:,}".replace(",", " "))
col4.metric("Доля аномалий", f"{anomaly_share:.2f}%")


if measurement_count == 0:
    st.warning("Для выбранных фильтров измерения не найдены.")
    st.stop()


# --------------------------------------------------
# Температура и солёность
# --------------------------------------------------

st.divider()
st.subheader("Температура и солёность океанической воды")

col1, col2 = st.columns(2)

with col1:
    st.metric(
        "Средняя температура",
        f"{kpi['avg_temperature']:.2f} °C"
        if pd.notna(kpi["avg_temperature"]) else "Нет данных",
    )

with col2:
    st.metric(
        "Средняя солёность",
        f"{kpi['avg_salinity']:.2f} PSU"
        if pd.notna(kpi["avg_salinity"]) else "Нет данных",
    )


# --------------------------------------------------
# Вертикальный профиль температуры
# --------------------------------------------------

temperature_query = f"""
    SELECT
        CASE
            WHEN pressure < 10 THEN '0–10 dbar'
            WHEN pressure < 50 THEN '10–50 dbar'
            WHEN pressure < 200 THEN '50–200 dbar'
            WHEN pressure < 500 THEN '200–500 dbar'
            WHEN pressure < 1000 THEN '500–1000 dbar'
            WHEN pressure < 2000 THEN '1000–2000 dbar'
            ELSE '2000+ dbar'
        END AS depth_layer,
        AVG(temperature) AS temperature_mean,
        COUNT(*) AS measurement_count
    FROM processed.measurements
    WHERE {base_condition}
      AND temperature IS NOT NULL
      AND pressure IS NOT NULL
    GROUP BY 1
"""

temperature_df = read_query(temperature_query, params)

depth_order = [
    "0–10 dbar",
    "10–50 dbar",
    "50–200 dbar",
    "200–500 dbar",
    "500–1000 dbar",
    "1000–2000 dbar",
    "2000+ dbar",
]

temperature_df["depth_layer"] = pd.Categorical(
    temperature_df["depth_layer"],
    categories=depth_order,
    ordered=True,
)

temperature_df = temperature_df.sort_values("depth_layer")

fig_temperature = px.line(
    temperature_df,
    x="temperature_mean",
    y="depth_layer",
    markers=True,
    orientation="h",
    title="Средняя температура по глубине",
    labels={
        "temperature_mean": "Температура, °C",
        "depth_layer": "Слой давления",
    },
)

fig_temperature.update_yaxes(autorange="reversed")
fig_temperature.update_layout(height=450)

st.plotly_chart(fig_temperature, use_container_width=True)


# --------------------------------------------------
# Распределение измерений по глубине
# --------------------------------------------------

depth_query = f"""
    SELECT
        CASE
            WHEN pressure < 10 THEN '0–10 dbar'
            WHEN pressure < 50 THEN '10–50 dbar'
            WHEN pressure < 200 THEN '50–200 dbar'
            WHEN pressure < 500 THEN '200–500 dbar'
            WHEN pressure < 1000 THEN '500–1000 dbar'
            WHEN pressure < 2000 THEN '1000–2000 dbar'
            ELSE '2000+ dbar'
        END AS depth_layer,
        COUNT(*) AS measurement_count
    FROM processed.measurements
    WHERE {base_condition}
      AND pressure IS NOT NULL
    GROUP BY 1
"""

depth_df = read_query(depth_query, params)

depth_df["depth_layer"] = pd.Categorical(
    depth_df["depth_layer"],
    categories=depth_order,
    ordered=True,
)

depth_df = depth_df.sort_values("depth_layer")

fig_depth = px.bar(
    depth_df,
    x="depth_layer",
    y="measurement_count",
    title="Количество измерений по глубинным слоям",
    labels={
        "depth_layer": "Слой давления",
        "measurement_count": "Количество измерений",
    },
)

st.plotly_chart(fig_depth, use_container_width=True)


# --------------------------------------------------
# Распределение аномалий
# --------------------------------------------------

st.divider()
st.subheader("Мониторинг потенциальных аномалий")

anomaly_distribution_query = """
    SELECT
        depth_layer,
        COUNT(*) AS anomaly_count
    FROM mart.measurement_anomalies
    WHERE measurement_time >= :start_date
      AND measurement_time < :end_date
      AND (:basin IS NULL OR basin = :basin)
    GROUP BY depth_layer
    ORDER BY anomaly_count DESC
"""

anomaly_df = read_query(anomaly_distribution_query, params)

if not anomaly_df.empty:
    fig_anomalies = px.bar(
        anomaly_df,
        x="depth_layer",
        y="anomaly_count",
        title="Распределение аномалий по глубинным слоям",
        labels={
            "depth_layer": "Глубинный слой",
            "anomaly_count": "Количество аномалий",
        },
    )

    st.plotly_chart(fig_anomalies, use_container_width=True)
else:
    st.info("Для выбранного периода аномалии не обнаружены.")


# --------------------------------------------------
# Уровни мониторинга профилей
# --------------------------------------------------

st.subheader("Уровни мониторинга профилей")

monitoring_query = """
    SELECT
        pm.monitoring_level,
        COUNT(DISTINCT pm.profile_id) AS profile_count
    FROM mart.profile_monitoring pm
    WHERE (:basin IS NULL OR pm.basin = :basin)
      AND EXISTS (
          SELECT 1
          FROM processed.measurements m
          WHERE m.profile_id = pm.profile_id
            AND m.analysis_valid = TRUE
            AND m.measurement_time >= :start_date
            AND m.measurement_time < :end_date
            AND (:basin IS NULL OR m.basin = :basin)
      )
    GROUP BY pm.monitoring_level
    ORDER BY profile_count DESC
"""

monitoring_df = read_query(monitoring_query, params)

if not monitoring_df.empty:
    fig_monitoring = px.pie(
        monitoring_df,
        names="monitoring_level",
        values="profile_count",
        hole=0.4,
        title="Распределение профилей по уровням мониторинга",
    )

    st.plotly_chart(fig_monitoring, use_container_width=True)


# --------------------------------------------------
# Таблица профилей с наибольшей долей аномалий
# --------------------------------------------------

st.subheader("Профили, требующие внимания")

profiles_query = """
    SELECT
        pm.profile_id,
        pm.basin,
        pm.dataset_source,
        pm.total_measurements,
        pm.anomaly_measurements,
        pm.anomaly_share_pct,
        pm.monitoring_level
    FROM mart.profile_monitoring pm
    WHERE (:basin IS NULL OR pm.basin = :basin)
      AND EXISTS (
          SELECT 1
          FROM processed.measurements m
          WHERE m.profile_id = pm.profile_id
            AND m.analysis_valid = TRUE
            AND m.measurement_time >= :start_date
            AND m.measurement_time < :end_date
            AND (:basin IS NULL OR m.basin = :basin)
      )
    ORDER BY pm.anomaly_share_pct DESC
    LIMIT 15
"""

profiles_df = read_query(profiles_query, params)

st.dataframe(
    profiles_df,
    use_container_width=True,
    hide_index=True,
)

# --------------------------------------------------
# Прогнозные модели температуры океана
# --------------------------------------------------

st.divider()
st.header("Прогнозная оценка температуры океана")

st.write(
    "Модели оценивают температуру воды на основе давления, "
    "солёности и принадлежности к океаническому бассейну."
)

MODEL_DIR = PROJECT_ROOT / "src" / "models"

try:
    linear_model = joblib.load(
        MODEL_DIR / "linear_regression.joblib"
    )
    forest_model = joblib.load(
        MODEL_DIR / "random_forest.joblib"
    )

    with open(
        MODEL_DIR / "model_metrics.json",
        "r",
        encoding="utf-8"
    ) as file:
        model_metrics = json.load(file)

    st.subheader("Качество обученных моделей")

    metrics = model_metrics["results"]

    metrics_df = pd.DataFrame([
        {
            "Модель": "Линейная регрессия",
            "MAE, °C": metrics["linear_regression"]["MAE"],
            "RMSE, °C": metrics["linear_regression"]["RMSE"],
            "R²": metrics["linear_regression"]["R2"],
        },
        {
            "Модель": "Random Forest",
            "MAE, °C": metrics["random_forest"]["MAE"],
            "RMSE, °C": metrics["random_forest"]["RMSE"],
            "R²": metrics["random_forest"]["R2"],
        },
    ])

    st.dataframe(
        metrics_df,
        use_container_width=True,
        hide_index=True
    )

    best_model = min(
        metrics,
        key=lambda name: metrics[name]["MAE"]
    )

    best_model_name = (
        "Random Forest"
        if best_model == "random_forest"
        else "Линейная регрессия"
    )

    st.success(
        f"Лучшая модель по MAE: {best_model_name}. "
        f"Средняя абсолютная ошибка: "
        f"{metrics[best_model]['MAE']:.4f} °C."
    )

    st.caption(
        f"Модели обучены на {model_metrics['total_measurements']:,} "
        f"измерениях из {model_metrics['total_profiles']} профилей Argo. "
        f"Обучающая выборка: {model_metrics['train_measurements']:,} "
        f"измерений; тестовая: {model_metrics['test_measurements']:,}."
    )

    st.divider()
    st.subheader("Интерактивная оценка температуры")

    st.write(
        "Задайте параметры воды, чтобы получить оценку "
        "температуры с помощью обученных моделей."
    )

    col1, col2, col3 = st.columns(3)

    with col1:
        prediction_pressure = st.number_input(
            "Давление, dbar",
            min_value=0.0,
            max_value=6000.0,
            value=500.0,
            step=10.0
        )

    with col2:
        prediction_salinity = st.number_input(
            "Солёность, PSU",
            min_value=0.0,
            max_value=42.0,
            value=35.0,
            step=0.1
        )

    with col3:
        prediction_basin = st.selectbox(
            "Океанический бассейн",
            options=basin_values,
            key="prediction_basin"
        )

    if st.button(
        "Рассчитать температуру",
        type="primary"
    ):
        prediction_input = pd.DataFrame([{
            "pressure": prediction_pressure,
            "salinity": prediction_salinity,
            "basin": prediction_basin
        }])

        linear_prediction = float(
            linear_model.predict(prediction_input)[0]
        )

        forest_prediction = float(
            forest_model.predict(prediction_input)[0]
        )

        result_col1, result_col2 = st.columns(2)

        with result_col1:
            st.metric(
                "Линейная регрессия",
                f"{linear_prediction:.2f} °C"
            )

        with result_col2:
            st.metric(
                "Random Forest",
                f"{forest_prediction:.2f} °C"
            )

        st.info(
            f"Разница между оценками моделей: "
            f"{abs(linear_prediction - forest_prediction):.2f} °C."
        )

        st.caption(
            "Полученные значения являются модельными оценками "
            "температуры при заданных параметрах, а не прогнозом "
            "температуры на будущую дату."
        )

except FileNotFoundError:
    st.error(
        "Файлы обученных моделей не найдены. "
        "Сначала выполните обучение моделей."
    )

except Exception as error:
    st.error(f"Ошибка при работе с прогнозными моделями: {error}")

st.caption(
    "Источник данных: база PostgreSQL argo_monitoring. "
    "Обновление данных на экране — до 5 минут после предыдущего запроса."
)
