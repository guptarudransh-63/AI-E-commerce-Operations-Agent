"""Tests for demand forecasting algorithms, metrics, zero-demand MAPE safety, and cold-start fallback."""

from __future__ import annotations

from datetime import date

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Product
from backend.services.forecasting_service import (
    calculate_mae,
    calculate_mape_safe,
    calculate_rmse,
    forecast_holt,
    forecast_series_compare,
    forecast_ses,
    forecast_sma,
    forecast_wma,
    get_product_forecast,
)


def test_accuracy_metrics_and_zero_demand_mape():
    actual = np.array([10.0, 0.0, 20.0, 0.0, 30.0])
    pred = np.array([12.0, 2.0, 18.0, 1.0, 27.0])

    assert round(calculate_mae(actual, pred), 2) == 2.0
    assert calculate_rmse(actual, pred) >= calculate_mae(actual, pred)

    mape_info = calculate_mape_safe(actual, pred)
    assert mape_info["zero_points_excluded"] == 2
    assert mape_info["valid_points"] == 3
    assert mape_info["mape"] == 13.33  # mean([20%, 10%, 10%])

    # All-zero actuals should not crash or divide by zero
    all_zero = calculate_mape_safe(np.zeros(5), np.ones(5))
    assert all_zero["mape"] is None
    assert all_zero["zero_points_excluded"] == 5


def test_all_four_forecasting_models():
    t = np.arange(45, dtype=float)
    series = 5.0 + 0.15 * t + np.sin(t * 0.4)

    for fn in (forecast_sma, forecast_wma, forecast_ses, forecast_holt):
        preds, std = fn(series, horizon=14)
        assert len(preds) == 14
        assert np.all(preds >= 0.0)
        assert std > 0

    comp = forecast_series_compare(series, date.today(), horizon=30)
    assert comp["cold_start"] is False
    model_names = {m["model"] for m in comp["model_comparison"]}
    assert model_names == {"SMA", "WMA", "SES", "HOLT"}
    assert len(comp["selected_forecast"]) == 30
    assert comp["horizons_summary"]["7"] <= comp["horizons_summary"]["14"] <= comp["horizons_summary"]["30"]
    for pt in comp["selected_forecast"]:
        assert pt["lower_95"] <= pt["predicted"] <= pt["upper_95"]


def test_cold_start_fallback_on_new_product(db_session: Session):
    cold_sku = db_session.execute(select(Product).where(Product.sku == "AU-2006")).scalar_one()
    fc = get_product_forecast(db_session, cold_sku.id, horizon=14)
    assert fc["cold_start"] is True
    assert fc["best_model"] == "COLD_START_BASELINE"
    assert len(fc["selected_forecast"]) == 14
