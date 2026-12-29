"""Executive Operations Dashboard aggregation, alert syncing, and grounded insight generator."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from backend.models import Alert, CustomerOrder, OrderItem, Product, PurchaseOrder
from backend.services.inventory_service import get_inventory_snapshot
from backend.services.order_service import get_order_exceptions
from backend.services.replenishment_service import compute_replenishment_plan
from backend.services.review_service import get_review_intelligence_summary
from backend.services.supplier_service import get_supplier_performance


def _pct_delta(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round(((current - previous) / previous) * 100.0, 1)


def sync_operational_alerts(db: Session) -> list[dict[str, Any]]:
    """Generate/refresh idempotent alerts from live operational signals."""
    inv = get_inventory_snapshot(db)
    exc = get_order_exceptions(db)
    sups = get_supplier_performance(db)

    desired: list[dict[str, Any]] = []
    for item in inv["items"]:
        if item["stockout_risk"] == "CRITICAL":
            desired.append(
                {
                    "dedup_key": f"ALT-STOCKOUT-{item['sku']}",
                    "alert_type": "STOCKOUT_RISK",
                    "severity": "CRITICAL",
                    "title": f"Critical Stockout Risk: {item['sku']}",
                    "message": (
                        f"{item['name']} has {item['available_stock']} available units "
                        f"({item['days_of_cover']}d cover vs {item['supplier_lead_time_days']}d lead time)."
                    ),
                    "entity_type": "PRODUCT",
                    "entity_id": item["sku"],
                    "recommended_action": "Review replenishment recommendation and draft a PO for manager approval.",
                    "is_demo": item["is_demo"],
                }
            )

    for e in exc["exceptions"][:12]:
        if e["severity"] in {"CRITICAL", "HIGH"}:
            desired.append(
                {
                    "dedup_key": f"ALT-ORD-{e['exception_type']}-{e['order_number']}",
                    "alert_type": e["exception_type"],
                    "severity": e["severity"],
                    "title": f"{e['exception_type'].replace('_', ' ').title()}: {e['order_number']}",
                    "message": e["summary"],
                    "entity_type": "ORDER",
                    "entity_id": e["order_number"],
                    "recommended_action": e["recommended_action"],
                    "is_demo": e["is_demo"],
                }
            )

    for s in sups:
        if s["delayed_pos"] > 0:
            desired.append(
                {
                    "dedup_key": f"ALT-SUP-DELAY-{s['code']}",
                    "alert_type": "SUPPLIER_DELAY",
                    "severity": "HIGH" if s["reliability_score"] < 70 else "MEDIUM",
                    "title": f"Delayed Supplier POs: {s['name']}",
                    "message": (
                        f"{s['delayed_pos']} delayed PO(s) ({', '.join(s['delayed_po_numbers'])}). "
                        f"Reliability score: {s['reliability_score']}/100."
                    ),
                    "entity_type": "SUPPLIER",
                    "entity_id": s["code"],
                    "recommended_action": "Generate a delayed PO follow-up email draft for operator approval.",
                    "is_demo": s["is_demo"],
                }
            )

    for spec in desired:
        existing = db.execute(select(Alert).where(Alert.dedup_key == spec["dedup_key"])).scalar_one_or_none()
        if existing is None:
            db.add(Alert(**spec, status="OPEN"))
        elif existing.status == "OPEN":
            existing.severity = spec["severity"]
            existing.message = spec["message"]
    db.commit()
    return list_alerts(db)


def list_alerts(db: Session, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    stmt = select(Alert).order_by(desc(Alert.created_at), desc(Alert.id)).limit(limit)
    if status:
        stmt = stmt.where(Alert.status == status.upper())
    rows = db.execute(stmt).scalars().all()
    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    out = [
        {
            "id": a.id,
            "alert_type": a.alert_type,
            "severity": a.severity,
            "status": a.status,
            "title": a.title,
            "message": a.message,
            "entity_type": a.entity_type,
            "entity_id": a.entity_id,
            "recommended_action": a.recommended_action,
            "resolved_by": a.resolved_by,
            "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
            "created_at": a.created_at.isoformat(),
            "is_demo": a.is_demo,
        }
        for a in rows
    ]
    out.sort(key=lambda x: (0 if x["status"] == "OPEN" else 1, sev_rank.get(x["severity"], 4)))
    return out


def get_executive_overview(db: Session, *, days: int = 30) -> dict[str, Any]:
    """Build complete executive operations control tower summary with verified figures."""
    now = datetime.now(timezone.utc)
    period_start = now - timedelta(days=days)
    prev_start = period_start - timedelta(days=days)

    cur_orders = (
        db.execute(
            select(CustomerOrder)
            .where(CustomerOrder.ordered_at >= period_start)
            .where(CustomerOrder.payment_status != "FAILED")
            .where(CustomerOrder.fulfillment_status != "CANCELLED")
        )
        .scalars()
        .all()
    )
    prev_orders = (
        db.execute(
            select(CustomerOrder)
            .where(CustomerOrder.ordered_at >= prev_start)
            .where(CustomerOrder.ordered_at < period_start)
            .where(CustomerOrder.payment_status != "FAILED")
            .where(CustomerOrder.fulfillment_status != "CANCELLED")
        )
        .scalars()
        .all()
    )

    total_rev = round(sum(o.total_amount for o in cur_orders), 2)
    prev_rev = round(sum(o.total_amount for o in prev_orders), 2)
    total_ord = len(cur_orders)
    prev_ord = len(prev_orders)
    aov = round(total_rev / total_ord, 2) if total_ord else 0.0
    prev_aov = round(prev_rev / prev_ord, 2) if prev_ord else 0.0

    # Daily revenue/orders trend
    daily_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"revenue": 0.0, "orders": 0})
    for o in cur_orders:
        day_key = o.ordered_at.strftime("%Y-%m-%d")
        daily_map[day_key]["revenue"] += o.total_amount
        daily_map[day_key]["orders"] += 1
    revenue_trend = [
        {"date": d, "revenue": round(v["revenue"], 2), "orders": v["orders"]}
        for d, v in sorted(daily_map.items())
    ]

    # Category revenue breakdown
    cat_rows = db.execute(
        select(Product.category, func.coalesce(func.sum(OrderItem.line_total), 0.0), func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(OrderItem, OrderItem.product_id == Product.id)
        .join(CustomerOrder, CustomerOrder.id == OrderItem.order_id)
        .where(CustomerOrder.ordered_at >= period_start)
        .where(CustomerOrder.payment_status != "FAILED")
        .where(CustomerOrder.fulfillment_status != "CANCELLED")
        .group_by(Product.category)
    ).all()
    revenue_by_category = [
        {"category": cat, "revenue": round(float(rev), 2), "units": int(units)}
        for cat, rev, units in sorted(cat_rows, key=lambda x: x[1], reverse=True)
    ]

    inv = get_inventory_snapshot(db)
    repl = compute_replenishment_plan(db, only_actionable=True)
    exc = get_order_exceptions(db)
    rev_sum = get_review_intelligence_summary(db, days=max(days, 30))
    suppliers = get_supplier_performance(db)

    pending_pos = db.execute(
        select(func.count(PurchaseOrder.id)).where(
            PurchaseOrder.status.in_(["DRAFT", "PENDING_APPROVAL", "APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED"])
        )
    ).scalar_one()
    delayed_pos = db.execute(
        select(func.count(PurchaseOrder.id)).where(PurchaseOrder.status == "DELAYED")
    ).scalar_one()
    pending_approval_pos = db.execute(
        select(func.count(PurchaseOrder.id)).where(PurchaseOrder.status == "PENDING_APPROVAL")
    ).scalar_one()

    alerts = sync_operational_alerts(db)
    open_alerts = [a for a in alerts if a["status"] == "OPEN"]

    # Grounded operational insights derived strictly from live database metrics
    insights: list[dict[str, str]] = []
    if inv["summary"]["critical_risk_count"] > 0:
        crit_skus = [i["sku"] for i in inv["items"] if i["stockout_risk"] == "CRITICAL"][:3]
        insights.append(
            {
                "severity": "CRITICAL",
                "title": "Immediate Stockout Exposure",
                "detail": (
                    f"{inv['summary']['critical_risk_count']} SKU(s) are at CRITICAL stockout risk "
                    f"(including {', '.join(crit_skus)}). Total replenishment spend across actionable "
                    f"CRITICAL/HIGH/MEDIUM items is ${repl['summary']['estimated_total_spend']:,.2f}."
                ),
                "module": "Replenishment Planning",
            }
        )
    if exc["summary"]["total_exceptions"] > 0:
        insights.append(
            {
                "severity": "HIGH",
                "title": "Active Fulfillment Exceptions",
                "detail": (
                    f"{exc['summary']['total_exceptions']} operational exception(s) affect "
                    f"{exc['summary']['affected_orders']} order(s), including "
                    f"{exc['summary']['by_type'].get('UNFULFILLED_OVER_48H', 0)} paid orders unfulfilled >48h "
                    f"and {exc['summary']['by_type'].get('FAILED_PAYMENT', 0)} failed payments."
                ),
                "module": "Order Monitoring",
            }
        )
    risky_sups = [s for s in suppliers if s["risk_tier"] == "AT_RISK"]
    if risky_sups:
        worst = risky_sups[0]
        insights.append(
            {
                "severity": "HIGH",
                "title": "Supplier Reliability Watchlist",
                "detail": (
                    f"{worst['name']} ({worst['code']}) has the lowest reliability score at "
                    f"{worst['reliability_score']}/100 with {worst['delayed_pos']} delayed PO(s) "
                    f"and +{worst['lead_time_variance_days']:.1f}d avg lead-time variance."
                ),
                "module": "Supplier Management",
            }
        )
    if rev_sum["topic_counts"] and rev_sum["topic_counts"][0]["count"] > 0:
        top_topic = rev_sum["topic_counts"][0]
        insights.append(
            {
                "severity": "MEDIUM",
                "title": "Top Customer Complaint Theme",
                "detail": (
                    f"'{top_topic['label']}' accounts for {top_topic['count']} mentions "
                    f"({top_topic['share_pct']:.1f}% of reviews). Overall negative review rate is "
                    f"{rev_sum['negative_pct']:.1f}% (avg rating {rev_sum['avg_rating']:.2f}/5)."
                ),
                "module": "Customer Reviews",
            }
        )

    return {
        "window_days": days,
        "has_demo_data": inv["summary"]["has_demo_data"],
        "kpis": {
            "total_revenue": total_rev,
            "revenue_delta_pct": _pct_delta(total_rev, prev_rev),
            "total_orders": total_ord,
            "orders_delta_pct": _pct_delta(total_ord, prev_ord),
            "average_order_value": aov,
            "aov_delta_pct": _pct_delta(aov, prev_aov),
            "inventory_cost_value": inv["summary"]["total_cost_value"],
            "inventory_retail_value": inv["summary"]["total_retail_value"],
            "stockout_risk_count": inv["summary"]["critical_risk_count"] + inv["summary"]["high_risk_count"],
            "critical_stockout_count": inv["summary"]["critical_risk_count"],
            "replenishment_needed_count": repl["summary"]["actionable_count"],
            "estimated_replenishment_spend": repl["summary"]["estimated_total_spend"],
            "pending_purchase_orders": int(pending_pos),
            "delayed_purchase_orders": int(delayed_pos),
            "pending_approval_pos": int(pending_approval_pos),
            "fulfillment_exceptions": exc["summary"]["total_exceptions"],
            "affected_exception_orders": exc["summary"]["affected_orders"],
            "avg_review_rating": rev_sum["avg_rating"],
            "positive_sentiment_pct": rev_sum["positive_pct"],
            "negative_sentiment_pct": rev_sum["negative_pct"],
            "open_alerts_count": len(open_alerts),
        },
        "revenue_trend": revenue_trend,
        "revenue_by_category": revenue_by_category,
        "stockout_risk_breakdown": {
            "CRITICAL": inv["summary"]["critical_risk_count"],
            "HIGH": inv["summary"]["high_risk_count"],
            "MEDIUM": inv["summary"]["medium_risk_count"],
            "HEALTHY": max(
                0,
                inv["summary"]["total_skus"]
                - inv["summary"]["critical_risk_count"]
                - inv["summary"]["high_risk_count"]
                - inv["summary"]["medium_risk_count"]
                - inv["summary"]["overstocked_count"],
            ),
            "OVERSTOCKED": inv["summary"]["overstocked_count"],
        },
        "top_risk_skus": inv["items"][:8],
        "sentiment_distribution": rev_sum["sentiment_distribution"],
        "insights": insights,
        "alerts": open_alerts[:10],
    }
