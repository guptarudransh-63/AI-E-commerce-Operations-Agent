"""Human-in-the-loop approval workflows for recommendations, POs, emails, and alerts."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.models import (
    Alert,
    EmailDraft,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    Recommendation,
    Supplier,
)
from backend.services.audit_service import log_audit_event


def _next_po_number(db: Session) -> str:
    today = date.today()
    count = db.execute(select(func.count(PurchaseOrder.id))).scalar_one()
    return f"PO-{today.year}-{2000 + count + 1}"


def decide_recommendation(
    db: Session,
    *,
    recommendation_id: int,
    decision: str,
    override_quantity: int | None,
    note: str | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    """Approve or reject a replenishment recommendation. Approving creates a Purchase Order."""
    action = decision.strip().upper()
    if action not in {"APPROVE", "REJECT"}:
        raise ValueError("Decision must be APPROVE or REJECT.")

    rec = db.execute(
        select(Recommendation).where(Recommendation.id == recommendation_id)
    ).scalar_one_or_none()
    if rec is None:
        raise LookupError(f"Recommendation {recommendation_id} not found.")
    if rec.status != "PENDING":
        raise ValueError(f"Recommendation {recommendation_id} is already '{rec.status}'.")

    now = datetime.now(timezone.utc)
    rec.reviewed_by = actor
    rec.reviewed_at = now
    rec.review_note = (note or "").strip() or None

    created_po_number = None
    if action == "REJECT":
        rec.status = "REJECTED"
        log_audit_event(
            db,
            actor=actor,
            actor_role=actor_role,
            action="RECOMMENDATION_REJECTED",
            entity_type="RECOMMENDATION",
            entity_id=rec.id,
            summary=f"Rejected recommendation #{rec.id}: {rec.title}",
            details={"note": rec.review_note},
        )
    else:
        rec.status = "APPROVED"
        if rec.rec_type == "REPLENISHMENT" and rec.product_id and rec.supplier_id:
            product = db.execute(select(Product).where(Product.id == rec.product_id)).scalar_one()
            supplier = db.execute(select(Supplier).where(Supplier.id == rec.supplier_id)).scalar_one()
            qty = int(override_quantity if override_quantity and override_quantity > 0 else (rec.recommended_quantity or product.min_order_qty))
            line_total = round(qty * product.unit_cost, 2)
            po = PurchaseOrder(
                po_number=_next_po_number(db),
                supplier_id=supplier.id,
                status="APPROVED",
                order_date=date.today(),
                expected_date=date.today() + timedelta(days=supplier.lead_time_days),
                total_amount=line_total,
                requested_by=rec.created_by,
                approved_by=actor,
                approved_at=now,
                notes=f"Created from approved Recommendation #{rec.id}. {rec.review_note or ''}".strip(),
                is_demo=False,
            )
            db.add(po)
            db.flush()
            db.add(
                PurchaseOrderItem(
                    purchase_order_id=po.id,
                    product_id=product.id,
                    quantity_ordered=qty,
                    quantity_received=0,
                    unit_cost=product.unit_cost,
                    line_total=line_total,
                )
            )
            rec.linked_po_id = po.id
            rec.status = "EXECUTED"
            created_po_number = po.po_number

            log_audit_event(
                db,
                actor=actor,
                actor_role=actor_role,
                action="PO_CREATED_FROM_APPROVAL",
                entity_type="PURCHASE_ORDER",
                entity_id=po.po_number,
                summary=f"Approved rec #{rec.id} and created PO {po.po_number} for {qty}x {product.sku} (${line_total:,.2f}).",
                details={
                    "recommendation_id": rec.id,
                    "product_sku": product.sku,
                    "quantity": qty,
                    "total_amount": line_total,
                    "supplier_code": supplier.code,
                },
            )
        else:
            log_audit_event(
                db,
                actor=actor,
                actor_role=actor_role,
                action="RECOMMENDATION_APPROVED",
                entity_type="RECOMMENDATION",
                entity_id=rec.id,
                summary=f"Approved recommendation #{rec.id}: {rec.title}",
            )

    db.commit()
    db.refresh(rec)
    return {
        "recommendation_id": rec.id,
        "status": rec.status,
        "reviewed_by": rec.reviewed_by,
        "reviewed_at": rec.reviewed_at.isoformat() if rec.reviewed_at else None,
        "linked_po_id": rec.linked_po_id,
        "linked_po_number": created_po_number,
    }


def decide_email_draft(
    db: Session,
    *,
    draft_id: int,
    decision: str,
    note: str | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    """Approve or reject a DRAFT supplier email (marks APPROVED; does not auto-transmit externally)."""
    action = decision.strip().upper()
    if action not in {"APPROVE", "REJECT"}:
        raise ValueError("Decision must be APPROVE or REJECT.")

    draft = db.execute(
        select(EmailDraft).options(joinedload(EmailDraft.supplier)).where(EmailDraft.id == draft_id)
    ).scalar_one_or_none()
    if draft is None:
        raise LookupError(f"Email draft {draft_id} not found.")
    if draft.status != "DRAFT":
        raise ValueError(f"Email draft {draft_id} is already '{draft.status}'.")

    draft.status = "APPROVED" if action == "APPROVE" else "REJECTED"
    draft.approved_by = actor
    draft.approved_at = datetime.now(timezone.utc)
    draft.approval_note = (note or "").strip() or None

    log_audit_event(
        db,
        actor=actor,
        actor_role=actor_role,
        action=f"EMAIL_DRAFT_{draft.status}",
        entity_type="EMAIL_DRAFT",
        entity_id=draft.id,
        summary=f"{draft.status} supplier email #{draft.id} to {draft.recipient_email} (not externally transmitted).",
        details={"subject": draft.subject, "note": draft.approval_note},
    )
    db.commit()
    db.refresh(draft)
    return {
        "id": draft.id,
        "status": draft.status,
        "approved_by": draft.approved_by,
        "approved_at": draft.approved_at.isoformat() if draft.approved_at else None,
        "approval_note": draft.approval_note,
        "delivery_mode": "SIMULATED_READY_TO_SEND" if draft.status == "APPROVED" else "NONE",
    }


def update_po_status(
    db: Session,
    *,
    po_id: int,
    new_status: str,
    note: str | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    """Advance Purchase Order status through safe state transitions."""
    target = new_status.strip().upper()
    allowed_statuses = {"APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED", "RECEIVED", "CANCELLED"}
    if target not in allowed_statuses:
        raise ValueError(f"Invalid target PO status '{target}'.")

    po = db.execute(
        select(PurchaseOrder).options(joinedload(PurchaseOrder.items)).where(PurchaseOrder.id == po_id)
    ).unique().scalar_one_or_none()
    if po is None:
        raise LookupError(f"Purchase order {po_id} not found.")

    old_status = po.status
    if old_status in {"RECEIVED", "CANCELLED"}:
        raise ValueError(f"Cannot modify PO {po.po_number} once status is '{old_status}'.")

    po.status = target
    now = datetime.now(timezone.utc)
    if target == "APPROVED":
        po.approved_by = actor
        po.approved_at = now
    elif target == "RECEIVED":
        po.received_date = date.today()
        # Update stock auditably for received PO items
        for item in po.items:
            remaining = item.quantity_ordered - item.quantity_received
            if remaining > 0:
                item.quantity_received = item.quantity_ordered
                product = db.execute(select(Product).where(Product.id == item.product_id)).scalar_one()
                product.current_stock += remaining
                from backend.models import InventoryMovement

                db.add(
                    InventoryMovement(
                        product_id=product.id,
                        movement_type="RECEIPT",
                        quantity_delta=remaining,
                        previous_stock=product.current_stock - remaining,
                        new_stock=product.current_stock,
                        reference_type="PO",
                        reference_id=po.po_number,
                        reason=f"Received PO {po.po_number}",
                        actor=actor,
                        is_demo=False,
                    )
                )
    if note:
        po.notes = f"{po.notes or ''}\n[{target} by {actor}] {note.strip()}".strip()

    log_audit_event(
        db,
        actor=actor,
        actor_role=actor_role,
        action="PO_STATUS_UPDATED",
        entity_type="PURCHASE_ORDER",
        entity_id=po.po_number,
        summary=f"PO {po.po_number} transitioned {old_status} -> {target}.",
        details={"old_status": old_status, "new_status": target, "note": note},
    )
    db.commit()
    return {"id": po.id, "po_number": po.po_number, "old_status": old_status, "status": po.status}


def update_alert_status(
    db: Session,
    *,
    alert_id: int,
    new_status: str,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    target = new_status.strip().upper()
    if target not in {"ACKNOWLEDGED", "RESOLVED", "OPEN"}:
        raise ValueError("Alert status must be OPEN, ACKNOWLEDGED, or RESOLVED.")
    alert = db.execute(select(Alert).where(Alert.id == alert_id)).scalar_one_or_none()
    if alert is None:
        raise LookupError(f"Alert {alert_id} not found.")
    alert.status = target
    if target == "RESOLVED":
        alert.resolved_by = actor
        alert.resolved_at = datetime.now(timezone.utc)
    log_audit_event(
        db,
        actor=actor,
        actor_role=actor_role,
        action=f"ALERT_{target}",
        entity_type="ALERT",
        entity_id=alert.id,
        summary=f"Marked alert '{alert.title}' as {target}.",
    )
    db.commit()
    return {"id": alert.id, "status": alert.status, "resolved_by": alert.resolved_by}
