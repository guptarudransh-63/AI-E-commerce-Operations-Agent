"""Immutable audit logging service."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from backend.models import AuditLog

logger = logging.getLogger(__name__)


def log_audit_event(
    db: Session,
    *,
    actor: str,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str | int | None = None,
    summary: str,
    status: str = "SUCCESS",
    details: dict[str, Any] | None = None,
    commit: bool = False,
) -> AuditLog:
    """Record an auditable event in the database and structured logger."""
    entry = AuditLog(
        actor=actor[:100],
        actor_role=actor_role[:32],
        action=action[:80],
        entity_type=entity_type[:60],
        entity_id=str(entity_id)[:64] if entity_id is not None else None,
        status=status[:24],
        summary=summary[:400],
        details=details or {},
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    logger.info(
        "AUDIT | %s | %s:%s | %s | %s",
        action,
        entity_type,
        entity_id,
        actor,
        summary,
    )
    return entry


def list_audit_logs(
    db: Session,
    *,
    entity_type: str | None = None,
    action: str | None = None,
    actor: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    stmt = select(AuditLog).order_by(desc(AuditLog.created_at), desc(AuditLog.id)).limit(limit)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor:
        stmt = stmt.where(AuditLog.actor == actor)
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "id": r.id,
            "actor": r.actor,
            "actor_role": r.actor_role,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "status": r.status,
            "summary": r.summary,
            "details": r.details,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
