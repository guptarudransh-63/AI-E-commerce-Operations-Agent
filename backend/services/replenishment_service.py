"""AI Replenishment Engine: ROP, Safety Stock, Net Order Qty, MOQ, and packaging multiples."""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from backend.config import get_settings
from backend.models import Product, Recommendation
from backend.services.forecasting_service import get_product_forecast
from backend.services.inventory_service import _get_incoming_po_quantities, compute_available_stock


def calculate_safety_stock(
    daily_demand_std: float,
    lead_time_days: int,
    service_level_z: float = 1.65,
) -> int:
    """Safety Stock = ceil(z * demand_std * sqrt(lead_time_days))."""
    if daily_demand_std <= 0 or lead_time_days <= 0:
        return 0
    return int(math.ceil(service_level_z * daily_demand_std * math.sqrt(lead_time_days)))


def calculate_reorder_point(
    avg_daily_demand: float,
    lead_time_days: int,
    safety_stock: int,
) -> int:
    """Reorder Point = Average Daily Demand * Supplier Lead Time + Safety Stock."""
    return int(math.ceil(max(0.0, avg_daily_demand) * max(1, lead_time_days) + max(0, safety_stock)))


def apply_moq_and_pack_multiple(raw_qty: int, min_order_qty: int, pack_multiple: int) -> int:
    """Enforce MOQ and round up to nearest packaging multiple when raw_qty > 0."""
    if raw_qty <= 0:
        return 0
    qty = max(raw_qty, max(1, min_order_qty))
    pack = max(1, pack_multiple)
    if qty % pack != 0:
        qty = ((qty // pack) + 1) * pack
    return int(qty)


def calculate_net_order_quantity(
    target_stock: int,
    available_stock: int,
    incoming_po_stock: int,
    min_order_qty: int = 1,
    pack_multiple: int = 1,
) -> dict[str, int]:
    """Net Order Quantity = max(0, Target Stock - Available Stock - Incoming PO Stock), then MOQ/pack."""
    raw = max(0, int(target_stock) - int(available_stock) - int(incoming_po_stock))
    adjusted = apply_moq_and_pack_multiple(raw, min_order_qty, pack_multiple)
    return {
        "raw_net_order_qty": raw,
        "recommended_order_qty": adjusted,
        "moq_applied": int(raw > 0 and raw < min_order_qty),
        "pack_rounded": int(adjusted > max(raw, min_order_qty) if raw > 0 else 0),
    }


def compute_replenishment_plan(db: Session, *, only_actionable: bool = False) -> dict[str, Any]:
    """Generate prioritized replenishment recommendations across all active SKUs."""
    settings = get_settings()
    products = (
        db.execute(
            select(Product).options(joinedload(Product.supplier)).where(Product.is_active.is_(True)).order_by(Product.sku)
        )
        .scalars()
        .all()
    )
    incoming_map = _get_incoming_po_quantities(db)

    recommendations: list[dict[str, Any]] = []
    priority_counts = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "NONE": 0}
    total_estimated_spend = 0.0

    for p in products:
        fc = get_product_forecast(db, p.id, horizon=30)
        lead_time = p.supplier.lead_time_days if p.supplier else 7
        avg_daily = max(0.0, float(fc["avg_daily_forecast"]))
        daily_std = max(float(fc["historical_daily_std"]), avg_daily * 0.35)
        available = compute_available_stock(p.current_stock, p.reserved_stock)
        incoming = incoming_map.get(p.id, 0)

        safety = max(1, calculate_safety_stock(daily_std, lead_time, settings.default_service_level_z))
        rop = calculate_reorder_point(avg_daily, lead_time, safety)

        # Target stock covers lead time + target days of cover + safety stock
        cover_days = max(p.target_days_of_cover, settings.target_coverage_days)
        trend_boost = 1.12 if fc["trend_direction"] == "INCREASING" else 1.0
        target_stock = int(math.ceil((avg_daily * trend_boost) * cover_days + safety))

        qty_info = calculate_net_order_quantity(
            target_stock=target_stock,
            available_stock=available,
            incoming_po_stock=incoming,
            min_order_qty=p.min_order_qty,
            pack_multiple=p.pack_multiple,
        )
        rec_qty = qty_info["recommended_order_qty"]
        est_cost = round(rec_qty * p.unit_cost, 2)
        inventory_position = available + incoming
        days_until_stockout = round(available / avg_daily, 1) if avg_daily > 0.05 else None

        # Priority determination
        if rec_qty == 0:
            priority = "NONE"
            reason = "Healthy inventory position including incoming PO stock."
        elif available == 0 or (days_until_stockout is not None and days_until_stockout <= max(4, lead_time * 0.6)):
            priority = "CRITICAL"
            reason = (
                f"Projected stockout in {days_until_stockout}d, shorter than {lead_time}d supplier lead time."
                if days_until_stockout is not None
                else "Available stock depleted."
            )
        elif inventory_position <= rop:
            priority = "HIGH"
            reason = f"Inventory position ({inventory_position}) is at or below Reorder Point ({rop})."
        elif days_until_stockout is not None and days_until_stockout <= lead_time + 10:
            priority = "MEDIUM"
            reason = f"Coverage ({days_until_stockout}d) approaching lead time + safety buffer."
        else:
            priority = "LOW"
            reason = "Proactive top-up to reach target coverage days."

        if fc["trend_direction"] == "INCREASING" and rec_qty > 0:
            reason += f" Demand trending UP ({fc['trend_pct']:+.1f}%)."
        if p.supplier and p.supplier.reliability_score < 70:
            reason += f" Warning: supplier reliability {p.supplier.reliability_score:.0f}/100."

        if only_actionable and rec_qty == 0:
            continue

        priority_counts[priority] += 1
        if priority in {"CRITICAL", "HIGH", "MEDIUM"}:
            total_estimated_spend += est_cost

        recommendations.append(
            {
                "product_id": p.id,
                "sku": p.sku,
                "product_name": p.name,
                "category": p.category,
                "supplier_id": p.supplier_id,
                "supplier_code": p.supplier.code if p.supplier else None,
                "supplier_name": p.supplier.name if p.supplier else "Unknown",
                "supplier_lead_time_days": lead_time,
                "supplier_reliability_score": p.supplier.reliability_score if p.supplier else 0.0,
                "current_stock": p.current_stock,
                "reserved_stock": p.reserved_stock,
                "available_stock": available,
                "incoming_po_stock": incoming,
                "inventory_position": inventory_position,
                "avg_daily_demand": round(avg_daily, 2),
                "demand_trend": fc["trend_direction"],
                "trend_pct": fc["trend_pct"],
                "forecast_model": fc["best_model"],
                "cold_start": fc["cold_start"],
                "safety_stock": safety,
                "reorder_point": rop,
                "target_stock": target_stock,
                "raw_net_order_qty": qty_info["raw_net_order_qty"],
                "recommended_order_qty": rec_qty,
                "min_order_qty": p.min_order_qty,
                "pack_multiple": p.pack_multiple,
                "unit_cost": p.unit_cost,
                "estimated_cost": est_cost,
                "days_until_stockout": days_until_stockout,
                "priority": priority,
                "rationale": reason,
            }
        )

    prio_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "NONE": 4}
    recommendations.sort(key=lambda r: (prio_rank[r["priority"]], -r["estimated_cost"]))

    return {
        "summary": {
            "total_evaluated": len(recommendations),
            "actionable_count": sum(1 for r in recommendations if r["recommended_order_qty"] > 0),
            "critical_count": priority_counts["CRITICAL"],
            "high_count": priority_counts["HIGH"],
            "medium_count": priority_counts["MEDIUM"],
            "low_count": priority_counts["LOW"],
            "estimated_total_spend": round(total_estimated_spend, 2),
        },
        "recommendations": recommendations,
    }


def sync_replenishment_recommendations(db: Session, created_by: str = "replenishment_engine") -> list[dict[str, Any]]:
    """Persist prioritized PENDING replenishment recommendations in DB (never auto-places POs!)."""
    plan = compute_replenishment_plan(db, only_actionable=True)
    synced = []

    for rec in plan["recommendations"]:
        if rec["priority"] not in {"CRITICAL", "HIGH", "MEDIUM"}:
            continue
        dedup_key = f"REPL-{rec['sku']}"
        existing = db.execute(
            select(Recommendation).where(Recommendation.dedup_key == dedup_key)
        ).scalar_one_or_none()

        if existing is None:
            obj = Recommendation(
                dedup_key=dedup_key,
                rec_type="REPLENISHMENT",
                priority=rec["priority"],
                status="PENDING",
                product_id=rec["product_id"],
                supplier_id=rec["supplier_id"],
                title=f"Reorder {rec['recommended_order_qty']}x {rec['sku']} ({rec['product_name']})",
                rationale=rec["rationale"],
                recommended_quantity=rec["recommended_order_qty"],
                estimated_cost=rec["estimated_cost"],
                metadata_json={
                    "sku": rec["sku"],
                    "available_stock": rec["available_stock"],
                    "incoming_po_stock": rec["incoming_po_stock"],
                    "reorder_point": rec["reorder_point"],
                    "safety_stock": rec["safety_stock"],
                    "target_stock": rec["target_stock"],
                    "avg_daily_demand": rec["avg_daily_demand"],
                    "min_order_qty": rec["min_order_qty"],
                    "pack_multiple": rec["pack_multiple"],
                    "unit_cost": rec["unit_cost"],
                    "supplier_name": rec["supplier_name"],
                    "days_until_stockout": rec["days_until_stockout"],
                },
                created_by=created_by,
            )
            db.add(obj)
            db.flush()
            synced.append(obj)
        elif existing.status == "PENDING":
            existing.priority = rec["priority"]
            existing.title = f"Reorder {rec['recommended_order_qty']}x {rec['sku']} ({rec['product_name']})"
            existing.rationale = rec["rationale"]
            existing.recommended_quantity = rec["recommended_order_qty"]
            existing.estimated_cost = rec["estimated_cost"]
            existing.metadata_json = {
                **existing.metadata_json,
                "available_stock": rec["available_stock"],
                "incoming_po_stock": rec["incoming_po_stock"],
                "reorder_point": rec["reorder_point"],
                "target_stock": rec["target_stock"],
                "avg_daily_demand": rec["avg_daily_demand"],
                "days_until_stockout": rec["days_until_stockout"],
            }
            synced.append(existing)

    db.commit()
    return list_saved_recommendations(db)


def list_saved_recommendations(db: Session, status: str | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(Recommendation)
        .options(joinedload(Recommendation.product))
        .order_by(desc(Recommendation.created_at), desc(Recommendation.id))
    )
    if status:
        stmt = stmt.where(Recommendation.status == status.upper())
    rows = db.execute(stmt).scalars().all()
    prio_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    items = [
        {
            "id": r.id,
            "rec_type": r.rec_type,
            "priority": r.priority,
            "status": r.status,
            "product_id": r.product_id,
            "sku": r.product.sku if r.product else r.metadata_json.get("sku"),
            "product_name": r.product.name if r.product else None,
            "supplier_id": r.supplier_id,
            "supplier_name": r.metadata_json.get("supplier_name"),
            "title": r.title,
            "rationale": r.rationale,
            "recommended_quantity": r.recommended_quantity,
            "estimated_cost": r.estimated_cost,
            "metadata": r.metadata_json,
            "created_by": r.created_by,
            "reviewed_by": r.reviewed_by,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "review_note": r.review_note,
            "linked_po_id": r.linked_po_id,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
    items.sort(key=lambda x: (0 if x["status"] == "PENDING" else 1, prio_rank.get(x["priority"], 4)))
    return items
