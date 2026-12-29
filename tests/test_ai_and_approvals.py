"""Tests for multi-agent AI orchestrator, safe tool execution, and DRAFT-only email workflows."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agents.orchestrator import handle_assistant_query, list_agents_metadata
from backend.agents.tools import execute_tool
from backend.models import Supplier


def test_agent_roster_has_7_agents():
    meta = list_agents_metadata()
    assert meta["orchestrator"]["id"] == "orchestrator"
    assert len(meta["specialists"]) == 6
    assert "draft_supplier_email" in meta["tools"]


def test_orchestrator_offline_tool_execution(db_session: Session):
    q_stock = handle_assistant_query(
        db_session,
        message="Which products are at risk of stockout?",
        force_offline=True,
    )
    assert q_stock["mode"] == "offline_deterministic"
    assert "Inventory Intelligence Agent" in q_stock["agents_invoked"]
    assert q_stock["tool_calls"][0]["tool"] == "get_stockout_risks"

    q_sup = handle_assistant_query(
        db_session,
        message="Which suppliers have the worst delivery performance?",
        force_offline=True,
    )
    assert "Supplier Intelligence Agent" in q_sup["agents_invoked"]

    q_email = handle_assistant_query(
        db_session,
        message="Generate a supplier replenishment email for SUP-APX.",
        force_offline=True,
    )
    assert "DRAFT" in q_email["response"]
    assert q_email["tool_calls"][0]["tool"] == "draft_supplier_email"


def test_email_draft_remains_draft_until_approved(client, db_session: Session):
    sup = db_session.execute(select(Supplier).where(Supplier.code == "SUP-NVO")).scalar_one()

    gen = client.post(
        "/api/v1/emails/generate",
        json={"supplier_id": sup.id, "purpose": "delayed_po"},
        headers={"X-User-Role": "operator"},
    )
    assert gen.status_code == 201
    draft = gen.json()
    assert draft["status"] == "DRAFT"

    # Operator cannot approve email
    op_deny = client.post(
        f"/api/v1/emails/{draft['id']}/decide",
        json={"decision": "APPROVE"},
        headers={"X-User-Role": "operator"},
    )
    assert op_deny.status_code == 403

    # Manager approves email (simulated queued, never auto-sent)
    mgr_ok = client.post(
        f"/api/v1/emails/{draft['id']}/decide",
        json={"decision": "APPROVE", "note": "Verified by manager"},
        headers={"X-User-Role": "manager"},
    )
    assert mgr_ok.status_code == 200
    assert mgr_ok.json()["status"] == "APPROVED"
    assert mgr_ok.json()["delivery_mode"] == "SIMULATED_READY_TO_SEND"


def test_unknown_tool_blocked(db_session: Session):
    res = execute_tool(db_session, tool_name="delete_all_inventory", arguments={})
    assert "error" in res
