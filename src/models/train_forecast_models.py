
"""Обучение двух моделей оценки температуры океана."""

import json
from pathlib import Path

import joblib
import pandas as pd

from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.visualization.db_connection import get_engine


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "src" / "models"
MODEL_DIR.mkdir(parents=True, exist_ok=True)

FEATURES = ["pressure", "salinity", "basin"]
TARGET = "temperature"


def load_data():
    """Получение корректных измерений из PostgreSQL."""
    query = """
        SELECT
            profile_id,
            basin,
            pressure,
            salinity,
            temperature
        FROM processed.measurements
        WHERE analysis_valid = TRUE
          AND pressure IS NOT NULL
          AND salinity IS NOT NULL
          AND temperature IS NOT NULL
          AND pressure BETWEEN 0 AND 6000
          AND temperature BETWEEN -2.5 AND 40
          AND salinity BETWEEN 0 AND 42
    """

    engine = get_engine()
    try:
        with engine.connect() as connection:
            df = pd.read_sql(query, connection)
    finally:
        engine.dispose()

    return df.dropna(subset=FEATURES + [TARGET, "profile_id"])


def main():
    df = load_data()

    if df["profile_id"].nunique() < 5:
        raise ValueError("Недостаточно профилей для обучения и проверки моделей.")

    X = df[FEATURES]
    y = df[TARGET]
    groups = df["profile_id"]

    # Разделение по профилям исключает попадание измерений
    # одного профиля одновременно в обучение и тест.
    splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=0.2,
        random_state=42
    )

    train_idx, test_idx = next(splitter.split(X, y, groups))

    X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
    y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]

    models = {
        "linear_regression": Pipeline([
            ("scaler", StandardScaler()),
            ("model", LinearRegression())
        ]),
        "random_forest": RandomForestRegressor(
            n_estimators=200,
            max_depth=20,
            min_samples_leaf=3,
            random_state=42,
            n_jobs=-1
        )
    }

    results = {}

    for name, model in models.items():
        model.fit(X_train, y_train)
        predictions = model.predict(X_test)

        rmse = mean_squared_error(y_test, predictions) ** 0.5

        results[name] = {
            "MAE": round(float(mean_absolute_error(y_test, predictions)), 4),
            "RMSE": round(float(rmse), 4),
            "R2": round(float(r2_score(y_test, predictions)), 4),
        }

        joblib.dump(model, MODEL_DIR / f"{name}.joblib")

        print(f"\nМодель: {name}")
        print(f"MAE:  {results[name]['MAE']}")
        print(f"RMSE: {results[name]['RMSE']}")
        print(f"R²:   {results[name]['R2']}")

    report = {
        "target": TARGET,
        "features": FEATURES,
        "total_measurements": len(df),
        "total_profiles": int(groups.nunique()),
        "train_measurements": len(train_idx),
        "test_measurements": len(test_idx),
        "train_profiles": int(groups.iloc[train_idx].nunique()),
        "test_profiles": int(groups.iloc[test_idx].nunique()),
        "results": results
    }

    report_path = MODEL_DIR / "model_metrics.json"
    with open(report_path, "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=4)

    print("\nОБУЧЕНИЕ ЗАВЕРШЕНО")
    print(f"Измерений: {len(df)}")
    print(f"Профилей: {groups.nunique()}")
    print(f"Результаты сохранены: {report_path}")


if __name__ == "__main__":
    main()
