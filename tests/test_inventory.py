"""Tests for inventory formulas, stockout detection, valuation, and auditable movements."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Product
from backend.services.inventory_service import (
    classify_stockout_risk,
    compute_available_stock,
    get_inventory_snapshot,
)


def test_available_stock_formula():
    assert compute_available_stock(50, 12) == 38
    assert compute_available_stock(10, 10) == 0
    assert compute_available_stock(5, 12) == 0  # clamped at 0


def test_stockout_risk_classification():
    assert classify_stockout_risk(0, 20, 0.0, 7) == "CRITICAL"
    assert classify_stockout_risk(6, 20, 2.0, 7) == "CRITICAL"
    assert classify_stockout_risk(25, 30, 8.0, 7) == "HIGH"
    assert classify_stockout_risk(45, 50, 20.0, 7) == "MEDIUM"
    assert classify_stockout_risk(100, 30, 45.0, 7) == "HEALTHY"
    assert classify_stockout_risk(500, 20, 180.0, 7) == "OVERSTOCKED"


def test_inventory_snapshot_and_auditable_adjustment(client, db_session: Session):
    snap = get_inventory_snapshot(db_session)
    assert snap["summary"]["total_skus"] >= 30
    assert snap["summary"]["critical_risk_count"] >= 1
    assert snap["summary"]["total_cost_value"] > 0

    for item in snap["items"]:
        assert item["available_stock"] == max(0, item["current_stock"] - item["reserved_stock"])

    prod = db_session.execute(select(Product).where(Product.sku == "EL-1002")).scalar_one()
    orig = prod.current_stock

    resp = client.post(
        "/api/v1/inventory/adjust",
        json={
            "product_id": prod.id,
            "movement_type": "RECEIPT",
            "quantity_delta": 15,
            "reason": "Unit test stock receipt",
        },
        headers={"X-User-Role": "operator", "X-Operator-Name": "pytest_op"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["new_stock"] == orig + 15
    assert body["available_stock"] == max(0, body["new_stock"] - body["reserved_stock"])

    # Viewer cannot mutate inventory
    denied = client.post(
        "/api/v1/inventory/adjust",
        json={
            "product_id": prod.id,
            "movement_type": "ADJUSTMENT",
            "quantity_delta": -1,
            "reason": "Should fail for viewer",
        },
        headers={"X-User-Role": "viewer"},
    )
    assert denied.status_code == 403
