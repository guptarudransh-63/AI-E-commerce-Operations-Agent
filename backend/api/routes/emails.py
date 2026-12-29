"""AI supplier email draft endpoints (DRAFT-only until explicit manager approval)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.schemas import (
    EmailDraftDecisionRequest,
    EmailDraftGenerateRequest,
    EmailDraftUpdateRequest,
)
from backend.security import Actor, require_role
from backend.services.approval_service import decide_email_draft
from backend.services.email_service import (
    generate_supplier_email_draft,
    list_email_drafts,
    update_email_draft,
)

router = APIRouter(prefix="/api/v1/emails", tags=["Supplier Email Drafts"])


@router.get("")
def get_drafts(
    draft_status: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    return {"drafts": list_email_drafts(db, status=draft_status)}


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_draft(
    payload: EmailDraftGenerateRequest,
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    try:
        return generate_supplier_email_draft(
            db,
            supplier_id=payload.supplier_id,
            purpose=payload.purpose,
            po_number=payload.po_number,
            sku=payload.sku,
            context_note=payload.context_note,
            generated_by=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/{draft_id}")
def edit_draft(
    draft_id: int,
    payload: EmailDraftUpdateRequest,
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    try:
        return update_email_draft(
            db,
            draft_id=draft_id,
            subject=payload.subject,
            body=payload.body,
            actor=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{draft_id}/decide")
def decide_draft(
    draft_id: int,
    payload: EmailDraftDecisionRequest,
    actor: Actor = Depends(require_role("manager")),
    db: Session = Depends(get_db),
):
    try:
        return decide_email_draft(
            db,
            draft_id=draft_id,
            decision=payload.decision,
            note=payload.note,
            actor=actor.name,
            actor_role=actor.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
