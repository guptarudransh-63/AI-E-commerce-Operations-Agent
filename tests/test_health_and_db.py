"""Tests for application health, DB connectivity, and idempotent demo seeding."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models import CustomerOrder, CustomerReview, Product, PurchaseOrder, Supplier
from backend.seed import seed_demo_data


def test_health_and_readiness(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["database_connected"] is True
    assert body["product_count"] >= 30
    assert body["ai_mode"] == "offline_deterministic"

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {"ready": True}


def test_demo_data_counts_and_flags(db_session: Session):
    products = db_session.execute(select(func.count(Product.id))).scalar_one()
    suppliers = db_session.execute(select(func.count(Supplier.id))).scalar_one()
    orders = db_session.execute(select(func.count(CustomerOrder.id))).scalar_one()
    reviews = db_session.execute(select(func.count(CustomerReview.id))).scalar_one()
    pos = db_session.execute(select(func.count(PurchaseOrder.id))).scalar_one()

    assert products >= 30
    assert suppliers >= 5
    assert orders >= 400
    assert reviews >= 150
    assert pos >= 12


def test_seed_is_idempotent(db_session: Session):
    before_products = db_session.execute(select(func.count(Product.id))).scalar_one()
    before_suppliers = db_session.execute(select(func.count(Supplier.id))).scalar_one()
    before_orders = db_session.execute(select(func.count(CustomerOrder.id))).scalar_one()
    before_reviews = db_session.execute(select(func.count(CustomerReview.id))).scalar_one()

    created = seed_demo_data(db_session)
    assert all(v == 0 for v in created.values())

    assert db_session.execute(select(func.count(Product.id))).scalar_one() == before_products
    assert db_session.execute(select(func.count(Supplier.id))).scalar_one() == before_suppliers
    assert db_session.execute(select(func.count(CustomerOrder.id))).scalar_one() == before_orders
    assert db_session.execute(select(func.count(CustomerReview.id))).scalar_one() == before_reviews
