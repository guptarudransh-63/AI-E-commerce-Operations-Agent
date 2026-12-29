"""Order fulfillment monitoring and exception detection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.services.order_service import get_order_exceptions, list_orders

router = APIRouter(prefix="/api/v1/orders", tags=["Order Monitoring"])


@router.get("")
def get_orders(
    payment_status: str | None = Query(default=None),
    fulfillment_status: str | None = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {
        "orders": list_orders(
            db,
            payment_status=payment_status,
            fulfillment_status=fulfillment_status,
            limit=limit,
        )
    }


@router.get("/exceptions")
def order_exceptions(
    severity: str | None = Query(default=None),
    exception_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return get_order_exceptions(
        db,
        severity=severity,
        exception_type=exception_type,
    )
