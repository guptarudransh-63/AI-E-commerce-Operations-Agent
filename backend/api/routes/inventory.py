"""Inventory intelligence endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Product
from backend.schemas import InventoryAdjustmentRequest
from backend.security import Actor, require_role
from backend.services.inventory_service import (
    get_inventory_snapshot,
    list_inventory_movements,
    record_inventory_adjustment,
)

router = APIRouter(prefix="/api/v1/inventory", tags=["Inventory"])


@router.get("")
def list_inventory(
    category: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    velocity: str | None = Query(default=None),
    search: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return get_inventory_snapshot(
        db,
        category=category,
        risk_level=risk_level,
        velocity=velocity,
        search=search,
    )


@router.get("/categories")
def list_categories(db: Session = Depends(get_db)):
    cats = db.execute(select(Product.category).distinct().order_by(Product.category)).scalars().all()
    return {"categories": list(cats)}


@router.get("/movements")
def get_movements(
    product_id: int | None = Query(default=None, ge=1),
    movement_type: str | None = Query(default=None),
    limit: int = Query(default=150, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {
        "movements": list_inventory_movements(
            db,
            product_id=product_id,
            movement_type=movement_type,
            limit=limit,
        )
    }


@router.post("/adjust", status_code=status.HTTP_201_CREATED)
def adjust_inventory(
    payload: InventoryAdjustmentRequest,
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    try:
        return record_inventory_adjustment(
            db,
            product_id=payload.product_id,
            movement_type=payload.movement_type,
            quantity_delta=payload.quantity_delta,
            reason=payload.reason,
            actor=actor.name,
            actor_role=actor.role,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
