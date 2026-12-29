"""Supplier intelligence endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.services.replenishment_service import compute_replenishment_plan
from backend.services.supplier_service import get_supplier_performance, list_purchase_orders

router = APIRouter(prefix="/api/v1/suppliers", tags=["Supplier Intelligence"])


@router.get("")
def get_suppliers(db: Session = Depends(get_db)):
    data = get_supplier_performance(db)
    return {
        "summary": {
            "total_suppliers": len(data),
            "at_risk_count": sum(1 for s in data if s["risk_tier"] == "AT_RISK"),
            "watch_count": sum(1 for s in data if s["risk_tier"] == "WATCH"),
            "good_count": sum(1 for s in data if s["risk_tier"] == "GOOD"),
            "avg_reliability_score": round(sum(s["reliability_score"] for s in data) / len(data), 1)
            if data
            else 0.0,
            "total_delayed_pos": sum(s["delayed_pos"] for s in data),
        },
        "suppliers": data,
    }


@router.get("/{supplier_id}/details")
def supplier_details(supplier_id: int, db: Session = Depends(get_db)):
    all_sups = get_supplier_performance(db)
    sup = next((s for s in all_sups if s["supplier_id"] == supplier_id), None)
    if sup is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Supplier not found.")
    pos = list_purchase_orders(db, supplier_id=supplier_id)
    plan = compute_replenishment_plan(db, only_actionable=True)
    recs = [r for r in plan["recommendations"] if r["supplier_id"] == supplier_id]
    return {
        "supplier": sup,
        "purchase_orders": pos,
        "replenishment_recommendations": recs,
    }


@router.get("/delayed")
def delayed_suppliers(
    min_delayed_pos: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
):
    data = [s for s in get_supplier_performance(db) if s["delayed_pos"] >= min_delayed_pos]
    return {"suppliers": data}
