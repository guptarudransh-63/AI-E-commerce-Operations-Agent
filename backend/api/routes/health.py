"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import check_db_health, get_db
from backend.models import Product

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(db: Session = Depends(get_db)):
    settings = get_settings()
    db_ok = check_db_health(db)
    sku_count = 0
    if db_ok:
        try:
            sku_count = int(db.execute(select(func.count(Product.id))).scalar_one())
        except Exception:
            sku_count = 0
    return {
        "status": "healthy" if db_ok else "degraded",
        "app_name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
        "database_connected": db_ok,
        "database_dialect": "sqlite" if settings.is_sqlite else "postgresql",
        "ai_mode": "openai_tool_calling" if settings.openai_enabled else "offline_deterministic",
        "demo_mode": settings.demo_mode,
        "product_count": sku_count,
    }


@router.get("/ready")
def readiness_check(db: Session = Depends(get_db)):
    if not check_db_health(db):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable.",
        )
    return {"ready": True}
