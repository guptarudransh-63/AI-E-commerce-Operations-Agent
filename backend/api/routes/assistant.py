"""Multi-agent AI Operations Assistant endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.agents.orchestrator import handle_assistant_query, list_agents_metadata
from backend.database import get_db
from backend.schemas import AssistantChatRequest
from backend.security import Actor, require_role

router = APIRouter(prefix="/api/v1/assistant", tags=["AI Operations Assistant"])


@router.get("/agents")
def get_agents():
    return list_agents_metadata()


@router.post("/chat")
def chat_with_assistant(
    payload: AssistantChatRequest,
    actor: Actor = Depends(require_role("viewer")),
    db: Session = Depends(get_db),
):
    try:
        return handle_assistant_query(
            db,
            message=payload.message,
            history=[m.model_dump() for m in payload.history],
            actor=actor.name,
            actor_role=actor.role,
            force_offline=payload.force_offline,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
