"""Executive operations dashboard endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.services.dashboard_service import get_executive_overview

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])


@router.get("/overview")
def dashboard_overview(
    days: int = Query(default=30, ge=7, le=180),
    db: Session = Depends(get_db),
):
    return get_executive_overview(db, days=days)
