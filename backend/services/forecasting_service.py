"""Demand Forecasting Engine: SMA, WMA, Single Exponential Smoothing, Holt's Linear Trend."""

from __future__ import annotations

import math
import warnings
from datetime import date, datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from statsmodels.tsa.holtwinters import Holt, SimpleExpSmoothing

from backend.models import CustomerOrder, OrderItem, Product

Z_95 = 1.96
SUPPORTED_HORIZONS = (7, 14, 30)
COLD_START_MIN_DAYS = 14
COLD_START_MIN_NONZERO = 4


def calculate_mae(actual: np.ndarray, predicted: np.ndarray) -> float:
    if len(actual) == 0:
        return 0.0
    return float(np.mean(np.abs(actual - predicted)))


def calculate_rmse(actual: np.ndarray, predicted: np.ndarray) -> float:
    if len(actual) == 0:
        return 0.0
    return float(np.sqrt(np.mean((actual - predicted) ** 2)))


def calculate_mape_safe(actual: np.ndarray, predicted: np.ndarray) -> dict[str, Any]:
    """MAPE with zero-demand protection: excludes zero actuals to avoid division by zero."""
    if len(actual) == 0:
        return {"mape": None, "valid_points": 0, "zero_points_excluded": 0, "smape": 0.0}

    mask = actual > 0
    zero_excluded = int(np.sum(~mask))
    valid_points = int(np.sum(mask))

    if valid_points == 0:
        mape_val = None
    else:
        mape_val = round(float(np.mean(np.abs((actual[mask] - predicted[mask]) / actual[mask])) * 100.0), 2)

    denom = np.abs(actual) + np.abs(predicted)
    smape_mask = denom > 0
    smape_val = (
        round(float(np.mean(2.0 * np.abs(actual[smape_mask] - predicted[smape_mask]) / denom[smape_mask]) * 100.0), 2)
        if np.any(smape_mask)
        else 0.0
    )

    return {
        "mape": mape_val,
        "valid_points": valid_points,
        "zero_points_excluded": zero_excluded,
        "smape": smape_val,
    }


def forecast_sma(series: np.ndarray, horizon: int, window: int = 7) -> tuple[np.ndarray, float]:
    if len(series) == 0:
        return np.zeros(horizon), 0.0
    w = min(window, len(series))
    level = float(np.mean(series[-w:]))
    preds = np.full(horizon, max(0.0, level))

    # In-sample residuals for uncertainty estimation
    residuals = []
    for i in range(w, len(series)):
        residuals.append(series[i] - float(np.mean(series[i - w : i])))
    resid_std = float(np.std(residuals)) if len(residuals) >= 2 else float(np.std(series[-w:]))
    return preds, max(0.1, resid_std)


def forecast_wma(series: np.ndarray, horizon: int, window: int = 7) -> tuple[np.ndarray, float]:
    if len(series) == 0:
        return np.zeros(horizon), 0.0
    w = min(window, len(series))
    weights = np.arange(1, w + 1, dtype=float)
    weights /= weights.sum()
    level = float(np.dot(series[-w:], weights))
    preds = np.full(horizon, max(0.0, level))

    residuals = []
    for i in range(w, len(series)):
        residuals.append(series[i] - float(np.dot(series[i - w : i], weights)))
    resid_std = float(np.std(residuals)) if len(residuals) >= 2 else float(np.std(series[-w:]))
    return preds, max(0.1, resid_std)


def forecast_ses(series: np.ndarray, horizon: int, alpha: float | None = None) -> tuple[np.ndarray, float]:
    if len(series) < 3 or np.all(series == series[0]):
        return forecast_sma(series, horizon, window=min(7, max(1, len(series))))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = SimpleExpSmoothing(series.astype(float), initialization_method="estimated")
            if alpha is not None:
                fit = model.fit(smoothing_level=alpha, optimized=False)
            else:
                fit = model.fit(optimized=True)
            preds = np.maximum(0.0, np.asarray(fit.forecast(horizon), dtype=float))
            resid_std = float(np.std(fit.resid)) if len(fit.resid) >= 2 else float(np.std(series))
            return preds, max(0.1, resid_std)
    except Exception:
        return forecast_sma(series, horizon, window=min(7, len(series)))


def forecast_holt(series: np.ndarray, horizon: int) -> tuple[np.ndarray, float]:
    if len(series) < 6 or np.all(series == series[0]):
        return forecast_ses(series, horizon)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model = Holt(series.astype(float), damped_trend=True, initialization_method="estimated")
            fit = model.fit(optimized=True)
            raw_preds = np.asarray(fit.forecast(horizon), dtype=float)
            preds = np.maximum(0.0, raw_preds)
            resid_std = float(np.std(fit.resid)) if len(fit.resid) >= 2 else float(np.std(series))
            return preds, max(0.1, resid_std)
    except Exception:
        return forecast_ses(series, horizon)


MODEL_FUNCS = {
    "SMA": forecast_sma,
    "WMA": forecast_wma,
    "SES": forecast_ses,
    "HOLT": forecast_holt,
}

MODEL_LABELS = {
    "SMA": "Simple Moving Average (7d)",
    "WMA": "Weighted Moving Average (7d)",
    "SES": "Single Exponential Smoothing",
    "HOLT": "Holt's Linear Trend (Damped)",
}


def build_daily_demand_series(db: Session, product_id: int, lookback_days: int = 100) -> pd.Series:
    """Construct contiguous daily unit demand series indexed by date (zero-filled)."""
    product = db.execute(select(Product).where(Product.id == product_id)).scalar_one_or_none()
    if product is None:
        raise LookupError(f"Product {product_id} not found.")

    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=lookback_days - 1)
    if product.launch_date and product.launch_date > start_date:
        start_date = product.launch_date

    rows = db.execute(
        select(
            func.date(CustomerOrder.ordered_at).label("ord_date"),
            func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"),
        )
        .join(OrderItem, OrderItem.order_id == CustomerOrder.id)
        .where(OrderItem.product_id == product_id)
        .where(CustomerOrder.payment_status != "FAILED")
        .where(CustomerOrder.fulfillment_status != "CANCELLED")
        .where(CustomerOrder.ordered_at >= datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc))
        .group_by(func.date(CustomerOrder.ordered_at))
    ).all()

    demand_map: dict[date, float] = {}
    for d_str, qty in rows:
        if isinstance(d_str, str):
            d_obj = date.fromisoformat(d_str[:10])
        else:
            d_obj = d_str
        demand_map[d_obj] = float(qty)

    # Build continuous date range up to yesterday/today
    idx = pd.date_range(start=start_date, end=today, freq="D")
    values = [demand_map.get(ts.date(), 0.0) for ts in idx]
    return pd.Series(values, index=idx, name=product.sku, dtype=float)


def _category_cold_start_mean(db: Session, category: str, exclude_product_id: int) -> float:
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    rows = db.execute(
        select(
            Product.id,
            func.coalesce(func.sum(OrderItem.quantity), 0),
        )
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(CustomerOrder, CustomerOrder.id == OrderItem.order_id)
        .where(Product.category == category)
        .where(Product.id != exclude_product_id)
        .where(CustomerOrder.ordered_at >= cutoff)
        .where(CustomerOrder.payment_status != "FAILED")
        .group_by(Product.id)
    ).all()
    if not rows:
        return 1.5
    daily_means = [float(qty) / 30.0 for _, qty in rows]
    return round(float(np.mean(daily_means)), 2)


def forecast_series_compare(
    series: np.ndarray,
    last_date: date,
    horizon: int = 30,
    cold_start_fallback_daily: float | None = None,
) -> dict[str, Any]:
    """Compare SMA, WMA, SES, and Holt's Linear Trend with holdout evaluation and CIs."""
    if horizon not in SUPPORTED_HORIZONS:
        raise ValueError(f"Horizon must be one of {SUPPORTED_HORIZONS}.")

    n = len(series)
    nonzero_days = int(np.sum(series > 0))
    is_cold_start = n < COLD_START_MIN_DAYS or nonzero_days < COLD_START_MIN_NONZERO

    if is_cold_start:
        own_mean = float(np.mean(series)) if n > 0 else 0.0
        if cold_start_fallback_daily is not None:
            blended_daily = 0.45 * own_mean + 0.55 * cold_start_fallback_daily if n > 0 else cold_start_fallback_daily
        else:
            blended_daily = own_mean if own_mean > 0 else 1.0
        resid_std = max(0.5, blended_daily * 0.45)

        future_dates = [(last_date + timedelta(days=h)).isoformat() for h in range(1, horizon + 1)]
        points = []
        for h, dt_str in enumerate(future_dates, start=1):
            spread = Z_95 * resid_std * math.sqrt(h / 2.5)
            points.append(
                {
                    "date": dt_str,
                    "day_ahead": h,
                    "predicted": round(blended_daily, 2),
                    "lower_95": round(max(0.0, blended_daily - spread), 2),
                    "upper_95": round(blended_daily + spread, 2),
                }
            )

        return {
            "cold_start": True,
            "cold_start_reason": (
                f"Insufficient history ({n} days observed, {nonzero_days} active demand days). "
                "Using blended category-peer cold-start baseline."
            ),
            "best_model": "COLD_START_BASELINE",
            "best_model_label": "Cold-Start Blended Baseline",
            "horizon_days": horizon,
            "model_comparison": [
                {
                    "model": "COLD_START_BASELINE",
                    "label": "Cold-Start Blended Baseline",
                    "mae": None,
                    "rmse": None,
                    "mape": None,
                    "smape": None,
                    "mape_valid_points": 0,
                    "zero_points_excluded": 0,
                    "forecast_total": round(blended_daily * horizon, 1),
                    "forecast_daily_avg": round(blended_daily, 2),
                    "is_best": True,
                }
            ],
            "forecasts_by_model": {
                "COLD_START_BASELINE": points,
            },
            "selected_forecast": points,
            "horizons_summary": {
                "7": round(blended_daily * 7, 1),
                "14": round(blended_daily * 14, 1),
                "30": round(blended_daily * 30, 1),
            },
            "trend_direction": "INSUFFICIENT_DATA",
            "trend_pct": 0.0,
            "avg_daily_forecast": round(blended_daily, 2),
            "residual_std": round(resid_std, 2),
        }

    # Holdout validation split (up to 14 days, at least 20% of data)
    test_size = min(14, max(5, n // 5))
    train = series[:-test_size]
    test = series[-test_size:]

    comparisons: list[dict[str, Any]] = []
    forecasts_by_model: dict[str, list[dict[str, Any]]] = {}
    model_horizons: dict[str, dict[str, float]] = {}

    future_dates = [(last_date + timedelta(days=h)).isoformat() for h in range(1, horizon + 1)]
    best_model = "SMA"
    best_rmse = float("inf")

    for name, fn in MODEL_FUNCS.items():
        # Backtest on holdout
        val_preds, _ = fn(train, test_size)
        mae = round(calculate_mae(test, val_preds), 3)
        rmse = round(calculate_rmse(test, val_preds), 3)
        mape_info = calculate_mape_safe(test, val_preds)

        # Fit on full history for forward forecast (max 30d for summary consistency)
        full_horizon = max(30, horizon)
        full_preds, resid_std = fn(series, full_horizon)
        fwd_preds = full_preds[:horizon]

        points = []
        for h, (dt_str, val) in enumerate(zip(future_dates, fwd_preds), start=1):
            spread = Z_95 * resid_std * math.sqrt(1.0 + (h - 1) * 0.08)
            p_val = float(val)
            points.append(
                {
                    "date": dt_str,
                    "day_ahead": h,
                    "predicted": round(p_val, 2),
                    "lower_95": round(max(0.0, p_val - spread), 2),
                    "upper_95": round(p_val + spread, 2),
                }
            )
        forecasts_by_model[name] = points
        model_horizons[name] = {
            "7": round(float(np.sum(full_preds[:7])), 1),
            "14": round(float(np.sum(full_preds[:14])), 1),
            "30": round(float(np.sum(full_preds[:30])), 1),
        }

        if rmse < best_rmse:
            best_rmse = rmse
            best_model = name

        comparisons.append(
            {
                "model": name,
                "label": MODEL_LABELS[name],
                "mae": mae,
                "rmse": rmse,
                "mape": mape_info["mape"],
                "smape": mape_info["smape"],
                "mape_valid_points": mape_info["valid_points"],
                "zero_points_excluded": mape_info["zero_points_excluded"],
                "forecast_total": round(float(np.sum(fwd_preds)), 1),
                "forecast_daily_avg": round(float(np.mean(fwd_preds)), 2),
                "residual_std": round(resid_std, 2),
                "is_best": False,
            }
        )

    for row in comparisons:
        row["is_best"] = row["model"] == best_model
    comparisons.sort(key=lambda r: r["rmse"] if r["rmse"] is not None else 999999)

    # Trend direction comparing recent 14d average vs prior 14d average
    if n >= 28:
        recent_avg = float(np.mean(series[-14:]))
        prior_avg = float(np.mean(series[-28:-14]))
        if prior_avg > 0.1:
            trend_pct = round(((recent_avg - prior_avg) / prior_avg) * 100.0, 1)
        else:
            trend_pct = 0.0
    else:
        trend_pct = 0.0

    if trend_pct >= 12.0:
        trend_dir = "INCREASING"
    elif trend_pct <= -12.0:
        trend_dir = "DECREASING"
    else:
        trend_dir = "STABLE"

    best_points = forecasts_by_model[best_model]
    best_row = next(r for r in comparisons if r["model"] == best_model)

    return {
        "cold_start": False,
        "cold_start_reason": None,
        "best_model": best_model,
        "best_model_label": MODEL_LABELS[best_model],
        "horizon_days": horizon,
        "holdout_days": test_size,
        "model_comparison": comparisons,
        "forecasts_by_model": forecasts_by_model,
        "selected_forecast": best_points,
        "horizons_summary": model_horizons[best_model],
        "trend_direction": trend_dir,
        "trend_pct": trend_pct,
        "avg_daily_forecast": best_row["forecast_daily_avg"],
        "residual_std": best_row["residual_std"],
    }


def get_product_forecast(db: Session, product_id: int, horizon: int = 30) -> dict[str, Any]:
    """Compute complete multi-model demand forecast for a product SKU."""
    product = db.execute(select(Product).where(Product.id == product_id)).scalar_one_or_none()
    if product is None:
        raise LookupError(f"Product {product_id} not found.")

    ts = build_daily_demand_series(db, product_id, lookback_days=100)
    fallback = _category_cold_start_mean(db, product.category, product.id) if len(ts) < COLD_START_MIN_DAYS else None

    result = forecast_series_compare(
        series=ts.values,
        last_date=ts.index[-1].date() if len(ts) > 0 else datetime.now(timezone.utc).date(),
        horizon=horizon,
        cold_start_fallback_daily=fallback,
    )

    history = [
        {"date": idx.date().isoformat(), "demand": round(float(val), 2)}
        for idx, val in zip(ts.index, ts.values)
    ]

    return {
        "product_id": product.id,
        "sku": product.sku,
        "product_name": product.name,
        "category": product.category,
        "history_days": len(ts),
        "historical_total": round(float(ts.sum()), 1),
        "historical_daily_avg": round(float(ts.mean()), 2) if len(ts) > 0 else 0.0,
        "historical_daily_std": round(float(ts.std()), 2) if len(ts) > 1 else 0.0,
        "history": history,
        **result,
    }


def get_portfolio_forecast_summary(db: Session, horizon: int = 30) -> dict[str, Any]:
    """Summarize best-model forecasts across all active SKUs."""
    products = db.execute(select(Product).where(Product.is_active.is_(True)).order_by(Product.sku)).scalars().all()
    summaries = []
    model_wins: dict[str, int] = {}
    cold_start_count = 0
    increasing_count = 0

    for p in products:
        fc = get_product_forecast(db, p.id, horizon=horizon)
        best = fc["best_model"]
        model_wins[best] = model_wins.get(best, 0) + 1
        if fc["cold_start"]:
            cold_start_count += 1
        if fc["trend_direction"] == "INCREASING":
            increasing_count += 1

        summaries.append(
            {
                "product_id": p.id,
                "sku": p.sku,
                "product_name": p.name,
                "category": p.category,
                "best_model": best,
                "cold_start": fc["cold_start"],
                "trend_direction": fc["trend_direction"],
                "trend_pct": fc["trend_pct"],
                "avg_daily_forecast": fc["avg_daily_forecast"],
                "forecast_7d": fc["horizons_summary"]["7"],
                "forecast_14d": fc["horizons_summary"]["14"],
                "forecast_30d": fc["horizons_summary"]["30"],
                "best_rmse": fc["model_comparison"][0]["rmse"],
                "best_mape": fc["model_comparison"][0]["mape"],
            }
        )

    summaries.sort(key=lambda x: x["forecast_30d"], reverse=True)
    return {
        "horizon_days": horizon,
        "total_skus": len(summaries),
        "cold_start_skus": cold_start_count,
        "increasing_demand_skus": increasing_count,
        "model_wins": model_wins,
        "products": summaries,
    }
