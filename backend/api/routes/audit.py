"""Audit logs, operational alerts, and admin seed endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.schemas import AlertStatusUpdateRequest
from backend.security import Actor, require_role
from backend.seed import seed_demo_data
from backend.services.approval_service import update_alert_status
from backend.services.audit_service import list_audit_logs
from backend.services.dashboard_service import list_alerts, sync_operational_alerts

router = APIRouter(prefix="/api/v1/audit", tags=["Audit & Alerts"])


@router.get("/logs")
def get_audit_logs(
    entity_type: str | None = Query(default=None),
    action: str | None = Query(default=None),
    actor: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {
        "logs": list_audit_logs(
            db,
            entity_type=entity_type,
            action=action,
            actor=actor,
            limit=limit,
        )
    }


@router.get("/alerts")
def get_alerts(
    alert_status: str | None = Query(default=None, alias="status"),
    refresh: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
):
    if refresh:
        sync_operational_alerts(db)
    return {"alerts": list_alerts(db, status=alert_status, limit=limit)}


@router.patch("/alerts/{alert_id}")
def patch_alert(
    alert_id: int,
    payload: AlertStatusUpdateRequest,
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    try:
        return update_alert_status(
            db,
            alert_id=alert_id,
            new_status=payload.status,
            actor=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/seed-demo")
def trigger_demo_seed(
    actor: Actor = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    created = seed_demo_data(db)
    db.commit()
    return {
        "status": "ok",
        "message": "Idempotent demo seed executed.",
        "created": created,
        "triggered_by": actor.name,
    }
