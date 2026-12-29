"""Tests for replenishment formulas, MOQ, packaging multiples, and human approval workflow."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.services.replenishment_service import (
    apply_moq_and_pack_multiple,
    calculate_net_order_quantity,
    calculate_reorder_point,
    calculate_safety_stock,
    compute_replenishment_plan,
)


def test_replenishment_formulas_and_moq():
    safety = calculate_safety_stock(daily_demand_std=2.0, lead_time_days=9, service_level_z=1.65)
    assert safety == 10  # ceil(1.65 * 2 * 3 = 9.9)

    rop = calculate_reorder_point(avg_daily_demand=4.5, lead_time_days=9, safety_stock=safety)
    assert rop == 51  # ceil(40.5 + 10 = 50.5)

    # Zero when covered
    q0 = calculate_net_order_quantity(target_stock=100, available_stock=70, incoming_po_stock=40, min_order_qty=20, pack_multiple=10)
    assert q0["raw_net_order_qty"] == 0
    assert q0["recommended_order_qty"] == 0

    # MOQ enforced
    q_moq = calculate_net_order_quantity(target_stock=100, available_stock=90, incoming_po_stock=0, min_order_qty=25, pack_multiple=10)
    assert q_moq["raw_net_order_qty"] == 10
    assert q_moq["recommended_order_qty"] == 30  # raised to 25 then rounded up to pack multiple 10
    assert q_moq["moq_applied"] == 1

    assert apply_moq_and_pack_multiple(0, 20, 5) == 0
    assert apply_moq_and_pack_multiple(22, 20, 6) == 24


def test_replenishment_plan_and_human_approval(client, db_session: Session):
    plan = compute_replenishment_plan(db_session, only_actionable=True)
    assert plan["summary"]["actionable_count"] >= 1
    assert plan["summary"]["critical_count"] >= 1

    # Sync recommendations (operator allowed; creates PENDING recs, NOT POs)
    sync_res = client.post(
        "/api/v1/replenishment/recommendations/sync",
        headers={"X-User-Role": "operator"},
    )
    assert sync_res.status_code == 201
    recs = sync_res.json()["recommendations"]
    pending = [r for r in recs if r["status"] == "PENDING"]
    assert len(pending) >= 1
    rec_id = pending[0]["id"]

    # Operator CANNOT approve recommendation into PO (requires manager)
    denied = client.post(
        f"/api/v1/replenishment/recommendations/{rec_id}/decide",
        json={"decision": "APPROVE"},
        headers={"X-User-Role": "operator"},
    )
    assert denied.status_code == 403

    # Manager approves -> creates PO safely and logs audit trail
    approved = client.post(
        f"/api/v1/replenishment/recommendations/{rec_id}/decide",
        json={"decision": "APPROVE", "note": "Approved in unit test"},
        headers={"X-User-Role": "manager", "X-Operator-Name": "test_mgr"},
    )
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "EXECUTED"
    assert body["linked_po_number"].startswith("PO-")
