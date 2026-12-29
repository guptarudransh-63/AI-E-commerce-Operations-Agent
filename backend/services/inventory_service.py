"""Inventory intelligence service: stock availability, risk, velocity, valuation, and auditable movements."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, joinedload

from backend.config import get_settings
from backend.models import CustomerOrder, InventoryMovement, OrderItem, Product, PurchaseOrder, PurchaseOrderItem
from backend.services.audit_service import log_audit_event

VALID_MOVEMENT_TYPES = {"RECEIPT", "SALE", "ADJUSTMENT", "RETURN", "RESERVE", "RELEASE", "DAMAGE"}


def compute_available_stock(current_stock: int, reserved_stock: int) -> int:
    """Core business formula: Available Stock = max(0, Current Stock - Reserved Stock)."""
    return max(0, int(current_stock) - int(reserved_stock))


def _get_incoming_po_quantities(db: Session) -> dict[int, int]:
    active_statuses = ("APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED")
    rows = db.execute(
        select(
            PurchaseOrderItem.product_id,
            func.coalesce(func.sum(PurchaseOrderItem.quantity_ordered - PurchaseOrderItem.quantity_received), 0),
        )
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_order_id)
        .where(PurchaseOrder.status.in_(active_statuses))
        .group_by(PurchaseOrderItem.product_id)
    ).all()
    return {int(pid): max(0, int(qty)) for pid, qty in rows}


def _get_30d_velocity(db: Session, days: int = 30) -> dict[int, dict[str, float]]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            OrderItem.product_id,
            func.coalesce(func.sum(OrderItem.quantity), 0),
            func.count(func.distinct(CustomerOrder.id)),
        )
        .join(CustomerOrder, CustomerOrder.id == OrderItem.order_id)
        .where(CustomerOrder.ordered_at >= cutoff)
        .where(CustomerOrder.payment_status != "FAILED")
        .where(CustomerOrder.fulfillment_status != "CANCELLED")
        .group_by(OrderItem.product_id)
    ).all()
    result: dict[int, dict[str, float]] = {}
    for pid, total_qty, ord_cnt in rows:
        result[int(pid)] = {
            "units_sold": float(total_qty),
            "avg_daily_demand": float(total_qty) / float(days),
            "order_count": float(ord_cnt),
        }
    return result


def classify_velocity(avg_daily_demand: float, units_30d: float) -> str:
    if avg_daily_demand >= 2.5 or units_30d >= 75:
        return "FAST_MOVING"
    if avg_daily_demand >= 0.9 or units_30d >= 27:
        return "MEDIUM"
    return "SLOW_MOVING"


def classify_stockout_risk(
    available_stock: int,
    reorder_level: int,
    days_of_cover: float | None,
    lead_time_days: int,
) -> str:
    settings = get_settings()
    if available_stock <= 0:
        return "CRITICAL"
    if days_of_cover is not None:
        if days_of_cover <= min(settings.critical_stock_days_threshold, max(3, lead_time_days * 0.7)):
            return "CRITICAL"
        if days_of_cover <= max(settings.low_stock_days_threshold, lead_time_days):
            return "HIGH"
        if available_stock <= reorder_level:
            return "MEDIUM"
        if days_of_cover > 120:
            return "OVERSTOCKED"
    else:
        if available_stock <= reorder_level * 0.5:
            return "HIGH"
        if available_stock <= reorder_level:
            return "MEDIUM"
    return "HEALTHY"


def get_inventory_snapshot(
    db: Session,
    *,
    category: str | None = None,
    risk_level: str | None = None,
    velocity: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    """Return full inventory metrics, valuations, stockout risk, and SKU velocity classification."""
    stmt = (
        select(Product)
        .options(joinedload(Product.supplier))
        .where(Product.is_active.is_(True))
        .order_by(Product.sku)
    )
    if category:
        stmt = stmt.where(Product.category == category)

    products = db.execute(stmt).scalars().all()
    incoming_map = _get_incoming_po_quantities(db)
    velocity_map = _get_30d_velocity(db, days=30)

    items: list[dict[str, Any]] = []
    total_cost_value = 0.0
    total_retail_value = 0.0
    total_units = 0
    total_available_units = 0
    total_reserved_units = 0
    risk_counts: dict[str, int] = defaultdict(int)
    velocity_counts: dict[str, int] = defaultdict(int)
    has_demo = False

    search_lc = search.strip().lower() if search else None

    for p in products:
        if p.is_demo:
            has_demo = True
        available = compute_available_stock(p.current_stock, p.reserved_stock)
        incoming = incoming_map.get(p.id, 0)
        vel = velocity_map.get(p.id, {"units_sold": 0.0, "avg_daily_demand": 0.0, "order_count": 0.0})
        avg_daily = round(vel["avg_daily_demand"], 2)
        units_30d = int(round(vel["units_sold"]))
        days_of_cover = round(available / vel["avg_daily_demand"], 1) if vel["avg_daily_demand"] > 0.05 else None
        lead_time = p.supplier.lead_time_days if p.supplier else 7
        risk = classify_stockout_risk(available, p.reorder_level, days_of_cover, lead_time)
        vel_class = classify_velocity(vel["avg_daily_demand"], vel["units_sold"])

        cost_val = round(p.current_stock * p.unit_cost, 2)
        retail_val = round(p.current_stock * p.unit_price, 2)
        margin_pct = round(((p.unit_price - p.unit_cost) / p.unit_price) * 100, 1) if p.unit_price > 0 else 0.0

        if search_lc and search_lc not in p.sku.lower() and search_lc not in p.name.lower() and search_lc not in p.category.lower():
            continue
        if risk_level and risk != risk_level.upper():
            continue
        if velocity and vel_class != velocity.upper():
            continue

        total_cost_value += cost_val
        total_retail_value += retail_val
        total_units += p.current_stock
        total_available_units += available
        total_reserved_units += p.reserved_stock
        risk_counts[risk] += 1
        velocity_counts[vel_class] += 1

        items.append(
            {
                "product_id": p.id,
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "supplier_id": p.supplier_id,
                "supplier_code": p.supplier.code if p.supplier else None,
                "supplier_name": p.supplier.name if p.supplier else "Unknown",
                "supplier_lead_time_days": lead_time,
                "supplier_reliability_score": p.supplier.reliability_score if p.supplier else 0.0,
                "unit_cost": p.unit_cost,
                "unit_price": p.unit_price,
                "margin_pct": margin_pct,
                "current_stock": p.current_stock,
                "reserved_stock": p.reserved_stock,
                "available_stock": available,
                "incoming_po_stock": incoming,
                "reorder_level": p.reorder_level,
                "safety_stock": p.safety_stock,
                "min_order_qty": p.min_order_qty,
                "pack_multiple": p.pack_multiple,
                "target_days_of_cover": p.target_days_of_cover,
                "units_sold_30d": units_30d,
                "avg_daily_demand": avg_daily,
                "days_of_cover": days_of_cover,
                "stockout_risk": risk,
                "low_stock": available <= p.reorder_level,
                "velocity_class": vel_class,
                "inventory_cost_value": cost_val,
                "inventory_retail_value": retail_val,
                "launch_date": p.launch_date.isoformat() if p.launch_date else None,
                "is_demo": p.is_demo,
            }
        )

    risk_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "HEALTHY": 3, "OVERSTOCKED": 4}
    items.sort(key=lambda x: (risk_order.get(x["stockout_risk"], 5), x["days_of_cover"] if x["days_of_cover"] is not None else 9999))

    return {
        "summary": {
            "total_skus": len(items),
            "total_units": total_units,
            "total_available_units": total_available_units,
            "total_reserved_units": total_reserved_units,
            "total_cost_value": round(total_cost_value, 2),
            "total_retail_value": round(total_retail_value, 2),
            "critical_risk_count": risk_counts["CRITICAL"],
            "high_risk_count": risk_counts["HIGH"],
            "medium_risk_count": risk_counts["MEDIUM"],
            "low_stock_count": sum(1 for x in items if x["low_stock"]),
            "overstocked_count": risk_counts["OVERSTOCKED"],
            "fast_moving_count": velocity_counts["FAST_MOVING"],
            "slow_moving_count": velocity_counts["SLOW_MOVING"],
            "has_demo_data": has_demo,
        },
        "items": items,
    }


def record_inventory_adjustment(
    db: Session,
    *,
    product_id: int,
    movement_type: str,
    quantity_delta: int,
    reason: str,
    actor: str,
    actor_role: str,
    reference_type: str = "MANUAL_ADJUSTMENT",
    reference_id: str | None = None,
) -> dict[str, Any]:
    """Apply an auditable stock change through deterministic validation."""
    mtype = movement_type.upper().strip()
    if mtype not in VALID_MOVEMENT_TYPES:
        raise ValueError(f"Unsupported movement_type '{mtype}'.")

    product = db.execute(select(Product).where(Product.id == product_id)).scalar_one_or_none()
    if product is None:
        raise LookupError(f"Product {product_id} not found.")

    previous_current = product.current_stock
    previous_reserved = product.reserved_stock

    if mtype == "RESERVE":
        new_reserved = previous_reserved + abs(quantity_delta)
        if new_reserved > product.current_stock:
            raise ValueError(
                f"Cannot reserve {abs(quantity_delta)} units; only {compute_available_stock(product.current_stock, previous_reserved)} available."
            )
        product.reserved_stock = new_reserved
        logged_delta = abs(quantity_delta)
        new_stock_val = product.current_stock
    elif mtype == "RELEASE":
        rel = min(abs(quantity_delta), previous_reserved)
        product.reserved_stock = previous_reserved - rel
        logged_delta = -rel
        new_stock_val = product.current_stock
    else:
        new_stock = previous_current + quantity_delta
        if new_stock < 0:
            raise ValueError(
                f"Adjustment would result in negative stock ({new_stock}) for SKU {product.sku}."
            )
        product.current_stock = new_stock
        if product.reserved_stock > product.current_stock:
            product.reserved_stock = product.current_stock
        logged_delta = quantity_delta
        new_stock_val = new_stock

    movement = InventoryMovement(
        product_id=product.id,
        movement_type=mtype,
        quantity_delta=logged_delta,
        previous_stock=previous_current,
        new_stock=new_stock_val,
        reference_type=reference_type,
        reference_id=reference_id,
        reason=reason[:300],
        actor=actor,
        is_demo=False,
    )
    db.add(movement)
    db.flush()

    log_audit_event(
        db,
        actor=actor,
        actor_role=actor_role,
        action=f"INVENTORY_{mtype}",
        entity_type="PRODUCT",
        entity_id=product.sku,
        summary=f"{mtype} {logged_delta:+d} units for {product.sku}: {previous_current} -> {new_stock_val} ({reason})",
        details={
            "product_id": product.id,
            "movement_id": movement.id,
            "movement_type": mtype,
            "quantity_delta": logged_delta,
            "previous_stock": previous_current,
            "new_stock": new_stock_val,
            "previous_reserved": previous_reserved,
            "new_reserved": product.reserved_stock,
            "reason": reason,
        },
    )
    db.commit()
    db.refresh(product)
    db.refresh(movement)

    return {
        "movement_id": movement.id,
        "product_id": product.id,
        "sku": product.sku,
        "movement_type": movement.movement_type,
        "quantity_delta": movement.quantity_delta,
        "previous_stock": movement.previous_stock,
        "new_stock": movement.new_stock,
        "reserved_stock": product.reserved_stock,
        "available_stock": compute_available_stock(product.current_stock, product.reserved_stock),
        "actor": movement.actor,
        "reason": movement.reason,
        "created_at": movement.created_at.isoformat(),
    }


def list_inventory_movements(
    db: Session,
    *,
    product_id: int | None = None,
    movement_type: str | None = None,
    limit: int = 150,
) -> list[dict[str, Any]]:
    stmt = (
        select(InventoryMovement)
        .options(joinedload(InventoryMovement.product))
        .order_by(desc(InventoryMovement.created_at), desc(InventoryMovement.id))
        .limit(limit)
    )
    if product_id is not None:
        stmt = stmt.where(InventoryMovement.product_id == product_id)
    if movement_type:
        stmt = stmt.where(InventoryMovement.movement_type == movement_type.upper())
    rows = db.execute(stmt).scalars().all()
    return [
        {
            "id": r.id,
            "product_id": r.product_id,
            "sku": r.product.sku if r.product else None,
            "product_name": r.product.name if r.product else None,
            "movement_type": r.movement_type,
            "quantity_delta": r.quantity_delta,
            "previous_stock": r.previous_stock,
            "new_stock": r.new_stock,
            "reference_type": r.reference_type,
            "reference_id": r.reference_id,
            "reason": r.reason,
            "actor": r.actor,
            "is_demo": r.is_demo,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
