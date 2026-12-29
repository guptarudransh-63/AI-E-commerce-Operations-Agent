"""AI Supplier Communication service: generates DRAFT-only supplier emails grounded in DB data."""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from backend.models import EmailDraft, Product, PurchaseOrder, Supplier
from backend.services.audit_service import log_audit_event
from backend.services.replenishment_service import compute_replenishment_plan
from backend.services.review_service import get_review_intelligence_summary

VALID_PURPOSES = {"replenishment", "delayed_po", "quality_complaint", "delivery_inquiry"}


def generate_supplier_email_draft(
    db: Session,
    *,
    supplier_id: int,
    purpose: str,
    context_note: str | None = None,
    po_number: str | None = None,
    sku: str | None = None,
    generated_by: str = "ai_assistant",
    actor_role: str = "operator",
) -> dict[str, Any]:
    """Create a grounded supplier email in strict DRAFT status (never sends autonomously)."""
    clean_purpose = purpose.strip().lower()
    if clean_purpose not in VALID_PURPOSES:
        raise ValueError(f"Unsupported purpose '{purpose}'. Must be one of {sorted(VALID_PURPOSES)}.")

    supplier = db.execute(select(Supplier).where(Supplier.id == supplier_id)).scalar_one_or_none()
    if supplier is None:
        raise LookupError(f"Supplier {supplier_id} not found.")

    rel_type: str | None = "SUPPLIER"
    rel_id: str | None = supplier.code

    if clean_purpose == "replenishment":
        plan = compute_replenishment_plan(db, only_actionable=True)
        sup_recs = [r for r in plan["recommendations"] if r["supplier_id"] == supplier.id]
        if sku:
            sup_recs = [r for r in sup_recs if r["sku"].upper() == sku.upper()] or sup_recs
        lines = []
        est_total = 0.0
        for r in sup_recs[:8]:
            lines.append(
                f"  - {r['sku']} ({r['product_name']}): Qty {r['recommended_order_qty']} "
                f"@ ${r['unit_cost']:.2f}/unit = ${r['estimated_cost']:,.2f} "
                f"[Avail: {r['available_stock']}, ROP: {r['reorder_point']}]"
            )
            est_total += r["estimated_cost"]

        if lines:
            items_block = "\n".join(lines) + f"\n\nEstimated Subtotal: ${est_total:,.2f}"
        else:
            items_block = "  - Pending confirmation of replenishment SKU quantities."

        subject = f"Replenishment Order Inquiry — {supplier.name} ({supplier.code})"
        body = (
            f"Dear {supplier.contact_name},\n\n"
            "We are preparing an upcoming replenishment purchase order and would like to confirm "
            "stock availability, current unit pricing, and projected ship dates for the following items:\n\n"
            f"{items_block}\n\n"
            f"Our planning assumes your quoted lead time of {supplier.lead_time_days} business days "
            f"under {supplier.payment_terms} terms.\n"
        )

    elif clean_purpose == "delayed_po":
        po = None
        if po_number:
            po = db.execute(
                select(PurchaseOrder).options(joinedload(PurchaseOrder.items)).where(PurchaseOrder.po_number == po_number)
            ).unique().scalar_one_or_none()
        if po is None:
            po = (
                db.execute(
                    select(PurchaseOrder)
                    .options(joinedload(PurchaseOrder.items))
                    .where(PurchaseOrder.supplier_id == supplier.id)
                    .where(PurchaseOrder.status.in_(["DELAYED", "IN_TRANSIT", "ORDERED"]))
                    .order_by(PurchaseOrder.expected_date)
                )
                .unique()
                .scalars()
                .first()
            )
        if po:
            rel_type = "PO"
            rel_id = po.po_number
            subject = f"Urgent Follow-Up: Delayed Purchase Order {po.po_number}"
            body = (
                f"Dear {supplier.contact_name},\n\n"
                f"Our operations control tower flagged purchase order {po.po_number} "
                f"(ordered {po.order_date.isoformat()}, expected {po.expected_date.isoformat()}, "
                f"value ${po.total_amount:,.2f}) as delayed / requiring urgent ETA confirmation.\n\n"
                "Please provide within 24 hours:\n"
                "  1. Root cause of the delay.\n"
                "  2. Revised dispatch date and carrier tracking reference.\n"
                "  3. Mitigation options for any high-priority backordered SKUs.\n"
            )
        else:
            subject = f"Lead-Time & Shipment Delay Follow-Up — {supplier.code}"
            body = (
                f"Dear {supplier.contact_name},\n\n"
                "Our records show elevated lead-time variance across recent purchase orders. "
                "Please share an updated fulfillment schedule and discuss preventive steps "
                "to bring delivery timelines back within our SLA.\n"
            )

    elif clean_purpose == "quality_complaint":
        rev_sum = get_review_intelligence_summary(db, days=90)
        sup_issues = [
            p for p in rev_sum["product_complaint_patterns"]
            if p["supplier_id"] == supplier.id and p["negative_count"] > 0
        ]
        if sku:
            sup_issues = [p for p in sup_issues if p["sku"].upper() == sku.upper()] or sup_issues
        bullet_lines = []
        for p in sup_issues[:5]:
            topics_str = ", ".join(p["top_topics"]) if p["top_topics"] else "General Quality"
            bullet_lines.append(
                f"  - {p['sku']} ({p['product_name']}): {p['negative_count']} negative reviews "
                f"({p['negative_rate_pct']:.1f}% neg rate) — Primary themes: {topics_str}"
            )
        issue_block = "\n".join(bullet_lines) if bullet_lines else "  - Recent customer feedback flags quality deviations requiring QA review."
        subject = f"Quality Assurance Review & Corrective Action Request — {supplier.code}"
        body = (
            f"Dear {supplier.contact_name},\n\n"
            "Over the past 90 days, our customer review monitoring system identified recurring quality "
            "and/or packaging concerns for products supplied by your team:\n\n"
            f"{issue_block}\n\n"
            "Please share your QA inspection findings for affected production batches and a corrective "
            "action plan (CAPA) before our next replenishment PO is released.\n"
        )

    else:  # delivery_inquiry
        ref_sku_text = ""
        if sku:
            prod = db.execute(select(Product).where(Product.sku == sku)).scalar_one_or_none()
            if prod:
                rel_type = "PRODUCT"
                rel_id = prod.sku
                ref_sku_text = f" specifically regarding {prod.sku} ({prod.name})"
        subject = f"Delivery Schedule & Carrier Tracking Inquiry — {supplier.code}"
        body = (
            f"Dear {supplier.contact_name},\n\n"
            f"We are reaching out to confirm upcoming delivery milestones and carrier tracking updates{ref_sku_text}.\n\n"
            "Could you please confirm current transit checkpoints, customs clearance status (if applicable), "
            "and expected dock arrival dates so our warehouse team can schedule receiving capacity?\n"
        )

    if context_note and context_note.strip():
        body += f"\nAdditional Context:\n{context_note.strip()}\n"

    body += (
        "\nNote: This draft requires operator approval prior to transmission.\n\n"
        "Best regards,\n"
        "Operations Control Tower Team"
    )

    draft = EmailDraft(
        supplier_id=supplier.id,
        purpose=clean_purpose,
        recipient_email=supplier.contact_email,
        subject=subject[:250],
        body=body,
        status="DRAFT",
        related_entity_type=rel_type,
        related_entity_id=rel_id,
        generated_by=generated_by,
        is_demo=False,
    )
    db.add(draft)
    db.flush()

    log_audit_event(
        db,
        actor=generated_by,
        actor_role=actor_role,
        action="EMAIL_DRAFT_CREATED",
        entity_type="EMAIL_DRAFT",
        entity_id=draft.id,
        summary=f"Created DRAFT ({clean_purpose}) email to {supplier.name} <{supplier.contact_email}>.",
        details={"supplier_id": supplier.id, "purpose": clean_purpose, "status": "DRAFT"},
    )
    db.commit()
    db.refresh(draft)
    return _serialize_draft(draft, supplier)


def _serialize_draft(draft: EmailDraft, supplier: Supplier | None = None) -> dict[str, Any]:
    sup = supplier or draft.supplier
    return {
        "id": draft.id,
        "supplier_id": draft.supplier_id,
        "supplier_code": sup.code if sup else None,
        "supplier_name": sup.name if sup else "Unknown",
        "purpose": draft.purpose,
        "recipient_email": draft.recipient_email,
        "subject": draft.subject,
        "body": draft.body,
        "status": draft.status,
        "related_entity_type": draft.related_entity_type,
        "related_entity_id": draft.related_entity_id,
        "generated_by": draft.generated_by,
        "approved_by": draft.approved_by,
        "approved_at": draft.approved_at.isoformat() if draft.approved_at else None,
        "approval_note": draft.approval_note,
        "created_at": draft.created_at.isoformat(),
        "is_demo": draft.is_demo,
    }


def list_email_drafts(db: Session, *, status: str | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(EmailDraft)
        .options(joinedload(EmailDraft.supplier))
        .order_by(desc(EmailDraft.created_at), desc(EmailDraft.id))
    )
    if status:
        stmt = stmt.where(EmailDraft.status == status.upper())
    rows = db.execute(stmt).scalars().all()
    return [_serialize_draft(r) for r in rows]


def update_email_draft(
    db: Session,
    *,
    draft_id: int,
    subject: str | None,
    body: str | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    draft = db.execute(
        select(EmailDraft).options(joinedload(EmailDraft.supplier)).where(EmailDraft.id == draft_id)
    ).scalar_one_or_none()
    if draft is None:
        raise LookupError(f"Email draft {draft_id} not found.")
    if draft.status != "DRAFT":
        raise ValueError(f"Cannot edit email draft in status '{draft.status}'. Only DRAFT emails can be edited.")
    if subject is not None and subject.strip():
        draft.subject = subject.strip()[:250]
    if body is not None and body.strip():
        draft.body = body.strip()

    log_audit_event(
        db,
        actor=actor,
        actor_role=actor_role,
        action="EMAIL_DRAFT_EDITED",
        entity_type="EMAIL_DRAFT",
        entity_id=draft.id,
        summary=f"Edited DRAFT email #{draft.id} ({draft.subject}).",
    )
    db.commit()
    db.refresh(draft)
    return _serialize_draft(draft)
