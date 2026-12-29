"""Demand forecasting endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.services.forecasting_service import (
    get_portfolio_forecast_summary,
    get_product_forecast,
)

router = APIRouter(prefix="/api/v1/forecasting", tags=["Demand Forecasting"])


@router.get("/portfolio")
def portfolio_forecast(
    horizon: int = Query(default=30, description="Forecast horizon in days (7, 14, or 30)"),
    db: Session = Depends(get_db),
):
    if horizon not in (7, 14, 30):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Horizon must be 7, 14, or 30 days.",
        )
    return get_portfolio_forecast_summary(db, horizon=horizon)


@router.get("/products/{product_id}")
def product_forecast(
    product_id: int,
    horizon: int = Query(default=30),
    db: Session = Depends(get_db),
):
    if horizon not in (7, 14, 30):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Horizon must be 7, 14, or 30 days.",
        )
    try:
        return get_product_forecast(db, product_id, horizon=horizon)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
