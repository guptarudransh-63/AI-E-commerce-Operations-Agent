"""Order Fulfillment Intelligence: detects operational exceptions with severity and actions."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from backend.config import get_settings
from backend.models import CustomerOrder


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def evaluate_order_exceptions(
    order: CustomerOrder,
    *,
    now: datetime | None = None,
    unfulfilled_sla_hours: int = 48,
    delayed_transit_days: int = 6,
) -> list[dict[str, Any]]:
    """Evaluate all operational exception rules for a single order."""
    ref_now = _ensure_utc(now) or datetime.now(timezone.utc)
    ordered_at = _ensure_utc(order.ordered_at) or ref_now
    shipped_at = _ensure_utc(order.shipped_at)
    edd = _ensure_utc(order.expected_delivery_date)

    exceptions: list[dict[str, Any]] = []
    age_hours = round((ref_now - ordered_at).total_seconds() / 3600.0, 1)

    # 1. Failed payment
    if order.payment_status == "FAILED":
        exceptions.append(
            {
                "exception_type": "FAILED_PAYMENT",
                "severity": "HIGH",
                "summary": f"Payment failed ({order.exception_note or 'gateway declined'}).",
                "recommended_action": "Notify customer to retry payment method; keep stock release timer active.",
            }
        )

    # 2. Paid but unfulfilled > 48h
    if (
        order.payment_status == "PAID"
        and order.fulfillment_status in {"UNFULFILLED", "PROCESSING"}
        and age_hours > unfulfilled_sla_hours
    ):
        sev = "CRITICAL" if age_hours >= unfulfilled_sla_hours * 1.5 else "HIGH"
        exceptions.append(
            {
                "exception_type": "UNFULFILLED_OVER_48H",
                "severity": sev,
                "summary": f"Paid order unfulfilled for {age_hours:.1f}h (SLA: {unfulfilled_sla_hours}h).",
                "recommended_action": "Escalate pick-pack queue immediately and check stock allocation blockers.",
            }
        )

    # 3. Missing tracking ID on shipped / in-transit / delivered order
    if order.fulfillment_status in {"SHIPPED", "IN_TRANSIT"} and not (order.tracking_id or "").strip():
        exceptions.append(
            {
                "exception_type": "MISSING_TRACKING_ID",
                "severity": "MEDIUM",
                "summary": f"Order marked {order.fulfillment_status} without a carrier tracking ID.",
                "recommended_action": "Sync tracking reference from 3PL/WMS manifest and update customer portal.",
            }
        )

    # 4. Delivery exception
    if order.fulfillment_status == "EXCEPTION":
        exceptions.append(
            {
                "exception_type": "DELIVERY_EXCEPTION",
                "severity": "CRITICAL",
                "summary": f"Carrier reported delivery exception: {order.exception_note or 'check carrier logs'}.",
                "recommended_action": "Contact carrier support to resolve address/damage issue and proactively update customer.",
            }
        )

    # 5. Delayed shipment (in transit too long)
    if order.fulfillment_status == "IN_TRANSIT" and shipped_at is not None:
        transit_days = (ref_now - shipped_at).total_seconds() / 86400.0
        if transit_days > delayed_transit_days:
            exceptions.append(
                {
                    "exception_type": "DELAYED_SHIPMENT",
                    "severity": "HIGH",
                    "summary": f"Shipment in transit for {transit_days:.1f} days (threshold: {delayed_transit_days}d).",
                    "recommended_action": "Open carrier trace ticket and send proactive delay update to customer.",
                }
            )

    # 6. Orders exceeding expected delivery date
    if (
        edd is not None
        and ref_now > edd
        and order.fulfillment_status not in {"DELIVERED", "CANCELLED"}
    ):
        days_past = round((ref_now - edd).total_seconds() / 86400.0, 1)
        exceptions.append(
            {
                "exception_type": "PAST_EXPECTED_DELIVERY",
                "severity": "HIGH" if days_past >= 2 else "MEDIUM",
                "summary": f"Exceeded expected delivery date by {days_past:.1f} day(s).",
                "recommended_action": "Prioritize carrier escalation and consider goodwill shipping credit upon approval.",
            }
        )

    return exceptions


def get_order_exceptions(
    db: Session,
    *,
    severity: str | None = None,
    exception_type: str | None = None,
) -> dict[str, Any]:
    """Scan all non-delivered / non-healthy orders and surface prioritized exceptions."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    orders = (
        db.execute(
            select(CustomerOrder)
            .options(joinedload(CustomerOrder.items))
            .where(
                (CustomerOrder.fulfillment_status != "DELIVERED")
                | (CustomerOrder.payment_status == "FAILED")
            )
            .order_by(desc(CustomerOrder.ordered_at))
        )
        .unique()
        .scalars()
        .all()
    )

    records: list[dict[str, Any]] = []
    type_counts: Counter[str] = Counter()
    sev_counts: Counter[str] = Counter()

    for order in orders:
        found = evaluate_order_exceptions(
            order,
            now=now,
            unfulfilled_sla_hours=settings.unfulfilled_sla_hours,
        )
        for exc in found:
            type_counts[exc["exception_type"]] += 1
            sev_counts[exc["severity"]] += 1
            if severity and exc["severity"] != severity.upper():
                continue
            if exception_type and exc["exception_type"] != exception_type.upper():
                continue
            ordered_at = _ensure_utc(order.ordered_at) or now
            records.append(
                {
                    "order_id": order.id,
                    "order_number": order.order_number,
                    "customer_name": order.customer_name,
                    "region": order.region,
                    "payment_status": order.payment_status,
                    "fulfillment_status": order.fulfillment_status,
                    "carrier": order.carrier,
                    "tracking_id": order.tracking_id,
                    "total_amount": order.total_amount,
                    "ordered_at": ordered_at.isoformat(),
                    "age_hours": round((now - ordered_at).total_seconds() / 3600.0, 1),
                    "expected_delivery_date": order.expected_delivery_date.isoformat()
                    if order.expected_delivery_date
                    else None,
                    "exception_type": exc["exception_type"],
                    "severity": exc["severity"],
                    "summary": exc["summary"],
                    "recommended_action": exc["recommended_action"],
                    "is_demo": order.is_demo,
                }
            )

    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    records.sort(key=lambda r: (sev_rank.get(r["severity"], 4), -r["age_hours"]))

    return {
        "summary": {
            "total_exceptions": sum(type_counts.values()),
            "affected_orders": len({r["order_id"] for r in records}),
            "critical_count": sev_counts["CRITICAL"],
            "high_count": sev_counts["HIGH"],
            "medium_count": sev_counts["MEDIUM"],
            "by_type": dict(type_counts),
        },
        "exceptions": records,
    }


def list_orders(
    db: Session,
    *,
    payment_status: str | None = None,
    fulfillment_status: str | None = None,
    limit: int = 150,
) -> list[dict[str, Any]]:
    stmt = (
        select(CustomerOrder)
        .options(joinedload(CustomerOrder.items))
        .order_by(desc(CustomerOrder.ordered_at))
        .limit(limit)
    )
    if payment_status:
        stmt = stmt.where(CustomerOrder.payment_status == payment_status.upper())
    if fulfillment_status:
        stmt = stmt.where(CustomerOrder.fulfillment_status == fulfillment_status.upper())

    orders = db.execute(stmt).unique().scalars().all()
    return [
        {
            "id": o.id,
            "order_number": o.order_number,
            "customer_name": o.customer_name,
            "customer_email": o.customer_email,
            "region": o.region,
            "payment_status": o.payment_status,
            "fulfillment_status": o.fulfillment_status,
            "carrier": o.carrier,
            "tracking_id": o.tracking_id,
            "item_count": sum(i.quantity for i in o.items),
            "total_amount": o.total_amount,
            "ordered_at": o.ordered_at.isoformat(),
            "shipped_at": o.shipped_at.isoformat() if o.shipped_at else None,
            "expected_delivery_date": o.expected_delivery_date.isoformat() if o.expected_delivery_date else None,
            "delivered_at": o.delivered_at.isoformat() if o.delivered_at else None,
            "exception_note": o.exception_note,
            "is_demo": o.is_demo,
        }
        for o in orders
    ]
