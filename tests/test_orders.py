"""Tests for order fulfillment exception detection rules."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.models import CustomerOrder
from backend.services.order_service import evaluate_order_exceptions, get_order_exceptions


def test_all_six_exception_rules_unit():
    now = datetime.now(timezone.utc)

    o_fail = CustomerOrder(
        order_number="T1", customer_name="A", customer_email="a@x.com",
        payment_status="FAILED", fulfillment_status="UNFULFILLED",
        ordered_at=now - timedelta(hours=2), total_amount=50,
    )
    assert any(e["exception_type"] == "FAILED_PAYMENT" for e in evaluate_order_exceptions(o_fail, now=now))

    o_48h = CustomerOrder(
        order_number="T2", customer_name="B", customer_email="b@x.com",
        payment_status="PAID", fulfillment_status="UNFULFILLED",
        ordered_at=now - timedelta(hours=70), total_amount=80,
    )
    assert any(e["exception_type"] == "UNFULFILLED_OVER_48H" for e in evaluate_order_exceptions(o_48h, now=now))

    o_missing_trk = CustomerOrder(
        order_number="T3", customer_name="C", customer_email="c@x.com",
        payment_status="PAID", fulfillment_status="SHIPPED",
        tracking_id=None, ordered_at=now - timedelta(hours=20),
        shipped_at=now - timedelta(hours=10), total_amount=90,
    )
    assert any(e["exception_type"] == "MISSING_TRACKING_ID" for e in evaluate_order_exceptions(o_missing_trk, now=now))

    o_delayed = CustomerOrder(
        order_number="T4", customer_name="D", customer_email="d@x.com",
        payment_status="PAID", fulfillment_status="IN_TRANSIT",
        tracking_id="TRK-1", ordered_at=now - timedelta(days=10),
        shipped_at=now - timedelta(days=8),
        expected_delivery_date=now - timedelta(days=2), total_amount=120,
    )
    types = {e["exception_type"] for e in evaluate_order_exceptions(o_delayed, now=now)}
    assert "DELAYED_SHIPMENT" in types
    assert "PAST_EXPECTED_DELIVERY" in types

    o_exc = CustomerOrder(
        order_number="T5", customer_name="E", customer_email="e@x.com",
        payment_status="PAID", fulfillment_status="EXCEPTION",
        tracking_id="TRK-2", ordered_at=now - timedelta(days=4),
        exception_note="Address missing", total_amount=60,
    )
    assert any(e["exception_type"] == "DELIVERY_EXCEPTION" for e in evaluate_order_exceptions(o_exc, now=now))


def test_seeded_order_exceptions(db_session: Session):
    res = get_order_exceptions(db_session)
    by_type = res["summary"]["by_type"]
    assert res["summary"]["total_exceptions"] >= 10
    assert by_type.get("FAILED_PAYMENT", 0) >= 1
    assert by_type.get("UNFULFILLED_OVER_48H", 0) >= 1
    assert by_type.get("MISSING_TRACKING_ID", 0) >= 1
    assert by_type.get("DELAYED_SHIPMENT", 0) >= 1
    assert by_type.get("DELIVERY_EXCEPTION", 0) >= 1
