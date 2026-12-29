"""Replenishment engine and human-in-the-loop approval endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.schemas import POStatusUpdateRequest, RecommendationDecisionRequest
from backend.security import Actor, require_role
from backend.services.approval_service import decide_recommendation, update_po_status
from backend.services.replenishment_service import (
    compute_replenishment_plan,
    list_saved_recommendations,
    sync_replenishment_recommendations,
)
from backend.services.supplier_service import list_purchase_orders

router = APIRouter(prefix="/api/v1/replenishment", tags=["Replenishment"])


@router.get("/plan")
def replenishment_plan(
    only_actionable: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    return compute_replenishment_plan(db, only_actionable=only_actionable)


@router.get("/recommendations")
def get_recommendations(
    rec_status: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    return {"recommendations": list_saved_recommendations(db, status=rec_status)}


@router.post("/recommendations/sync", status_code=status.HTTP_201_CREATED)
def generate_recommendations(
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    recs = sync_replenishment_recommendations(db, created_by=actor.name)
    return {"recommendations": recs, "count": len(recs)}


@router.post("/recommendations/{recommendation_id}/decide")
def approve_or_reject_recommendation(
    recommendation_id: int,
    payload: RecommendationDecisionRequest,
    actor: Actor = Depends(require_role("manager")),
    db: Session = Depends(get_db),
):
    try:
        return decide_recommendation(
            db,
            recommendation_id=recommendation_id,
            decision=payload.decision,
            override_quantity=payload.override_quantity,
            note=payload.note,
            actor=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/purchase-orders")
def get_purchase_orders(
    po_status: str | None = Query(default=None, alias="status"),
    supplier_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    return {"purchase_orders": list_purchase_orders(db, status=po_status, supplier_id=supplier_id)}


@router.patch("/purchase-orders/{po_id}/status")
def change_po_status(
    po_id: int,
    payload: POStatusUpdateRequest,
    actor: Actor = Depends(require_role("manager")),
    db: Session = Depends(get_db),
):
    try:
        return update_po_status(
            db,
            po_id=po_id,
            new_status=payload.status,
            note=payload.note,
            actor=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
