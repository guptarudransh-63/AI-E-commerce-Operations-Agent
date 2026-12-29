"""Supplier Intelligence service: lead-time tracking, reliability scoring, PO history, comparison."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from backend.models import CustomerReview, PurchaseOrder, PurchaseOrderItem, Supplier


def compute_reliability_score(
    *,
    on_time_rate_pct: float,
    avg_lead_time_variance_days: float,
    quality_negative_rate_pct: float,
    delayed_po_count: int,
) -> float:
    """Weighted deterministic supplier reliability score (0–100)."""
    on_time_component = max(0.0, min(100.0, on_time_rate_pct)) * 0.40
    # Penalize each day of average delay past quoted ETA
    lead_penalty = max(0.0, avg_lead_time_variance_days) * 9.0
    lead_component = max(0.0, 100.0 - lead_penalty) * 0.25
    quality_component = max(0.0, 100.0 - quality_negative_rate_pct * 1.4) * 0.20
    active_delay_component = max(0.0, 100.0 - delayed_po_count * 35.0) * 0.15
    score = on_time_component + lead_component + quality_component + active_delay_component
    return round(max(0.0, min(100.0, score)), 1)


def get_supplier_performance(db: Session, *, update_cached_score: bool = False) -> list[dict[str, Any]]:
    """Compute live supplier metrics, lead-time adherence, delayed POs, and reliability rankings."""
    today = date.today()
    suppliers = (
        db.execute(
            select(Supplier)
            .options(joinedload(Supplier.products), joinedload(Supplier.purchase_orders))
            .order_by(Supplier.name)
        )
        .unique()
        .scalars()
        .all()
    )

    # Defect / complaint sentiment per supplier
    reviews = (
        db.execute(
            select(CustomerReview).options(joinedload(CustomerReview.product))
        )
        .scalars()
        .all()
    )
    sup_reviews: dict[int, list[CustomerReview]] = {}
    for r in reviews:
        if r.product:
            sup_reviews.setdefault(r.product.supplier_id, []).append(r)

    results: list[dict[str, Any]] = []
    for s in suppliers:
        pos = s.purchase_orders
        received_pos = [p for p in pos if p.status == "RECEIVED" and p.received_date is not None]
        delayed_pos = [
            p
            for p in pos
            if p.status == "DELAYED"
            or (p.status in {"APPROVED", "ORDERED", "IN_TRANSIT"} and p.expected_date < today)
        ]
        open_pos = [
            p for p in pos if p.status in {"DRAFT", "PENDING_APPROVAL", "APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED"}
        ]

        on_time_count = 0
        actual_leads: list[int] = []
        variances: list[int] = []
        for p in received_pos:
            lead = (p.received_date - p.order_date).days
            var = (p.received_date - p.expected_date).days
            actual_leads.append(max(1, lead))
            variances.append(var)
            if var <= 1:  # allow 1-day freight buffer
                on_time_count += 1

        on_time_rate = (on_time_count / len(received_pos)) * 100.0 if received_pos else 85.0
        avg_actual_lead = round(sum(actual_leads) / len(actual_leads), 1) if actual_leads else float(s.lead_time_days)
        avg_variance = round(sum(variances) / len(variances), 1) if variances else 0.0

        revs = sup_reviews.get(s.id, [])
        neg_revs = sum(1 for r in revs if r.sentiment_label == "NEGATIVE")
        neg_rate = (neg_revs / len(revs)) * 100.0 if revs else 0.0

        if received_pos or revs or delayed_pos:
            score = compute_reliability_score(
                on_time_rate_pct=on_time_rate,
                avg_lead_time_variance_days=avg_variance,
                quality_negative_rate_pct=neg_rate,
                delayed_po_count=len(delayed_pos),
            )
        else:
            score = s.reliability_score

        if update_cached_score and abs(s.reliability_score - score) >= 0.5:
            s.reliability_score = score

        risk_tier = "GOOD" if score >= 85 else ("WATCH" if score >= 70 else "AT_RISK")
        total_po_spend = round(sum(p.total_amount for p in pos if p.status != "CANCELLED"), 2)

        results.append(
            {
                "supplier_id": s.id,
                "code": s.code,
                "name": s.name,
                "contact_name": s.contact_name,
                "contact_email": s.contact_email,
                "phone": s.phone,
                "country": s.country,
                "category_focus": s.category_focus,
                "payment_terms": s.payment_terms,
                "quoted_lead_time_days": s.lead_time_days,
                "avg_actual_lead_time_days": avg_actual_lead,
                "lead_time_variance_days": avg_variance,
                "total_pos": len(pos),
                "received_pos": len(received_pos),
                "open_pos": len(open_pos),
                "delayed_pos": len(delayed_pos),
                "delayed_po_numbers": [p.po_number for p in delayed_pos],
                "on_time_delivery_pct": round(on_time_rate, 1),
                "total_po_spend": total_po_spend,
                "sku_count": len(s.products),
                "low_stock_skus": sum(1 for p in s.products if p.available_stock <= p.reorder_level),
                "review_count": len(revs),
                "negative_review_pct": round(neg_rate, 1),
                "reliability_score": score,
                "risk_tier": risk_tier,
                "notes": s.notes,
                "is_demo": s.is_demo,
            }
        )

    if update_cached_score:
        db.commit()

    results.sort(key=lambda r: r["reliability_score"])
    return results


def list_purchase_orders(
    db: Session,
    *,
    status: str | None = None,
    supplier_id: int | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(PurchaseOrder)
        .options(
            joinedload(PurchaseOrder.supplier),
            joinedload(PurchaseOrder.items).joinedload(PurchaseOrderItem.product),
        )
        .order_by(desc(PurchaseOrder.order_date), desc(PurchaseOrder.id))
    )
    if status:
        stmt = stmt.where(PurchaseOrder.status == status.upper())
    if supplier_id is not None:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)

    pos = db.execute(stmt).unique().scalars().all()
    out = []
    today = date.today()
    for po in pos:
        is_overdue = po.status in {"APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED"} and po.expected_date < today
        out.append(
            {
                "id": po.id,
                "po_number": po.po_number,
                "supplier_id": po.supplier_id,
                "supplier_code": po.supplier.code if po.supplier else None,
                "supplier_name": po.supplier.name if po.supplier else "Unknown",
                "status": po.status,
                "is_overdue": is_overdue,
                "days_overdue": (today - po.expected_date).days if is_overdue else 0,
                "order_date": po.order_date.isoformat(),
                "expected_date": po.expected_date.isoformat(),
                "received_date": po.received_date.isoformat() if po.received_date else None,
                "total_amount": po.total_amount,
                "requested_by": po.requested_by,
                "approved_by": po.approved_by,
                "approved_at": po.approved_at.isoformat() if po.approved_at else None,
                "notes": po.notes,
                "is_demo": po.is_demo,
                "items": [
                    {
                        "id": it.id,
                        "product_id": it.product_id,
                        "sku": it.product.sku if it.product else None,
                        "product_name": it.product.name if it.product else None,
                        "quantity_ordered": it.quantity_ordered,
                        "quantity_received": it.quantity_received,
                        "unit_cost": it.unit_cost,
                        "line_total": it.line_total,
                    }
                    for it in po.items
                ],
            }
        )
    return out
