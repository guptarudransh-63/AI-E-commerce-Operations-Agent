"""Safe, deterministic tool registry for AI agents (read-only + DRAFT-only email generation).

SECURITY INVARIANT:
No tool in this registry can modify inventory, issue refunds, place/approve purchase orders,
or send external communications. All state-changing actions require deterministic backend
services and explicit human operator approval.
"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Product, Supplier
from backend.services.audit_service import log_audit_event
from backend.services.email_service import generate_supplier_email_draft
from backend.services.forecasting_service import get_portfolio_forecast_summary, get_product_forecast
from backend.services.inventory_service import get_inventory_snapshot
from backend.services.order_service import get_order_exceptions
from backend.services.replenishment_service import compute_replenishment_plan
from backend.services.review_service import get_review_intelligence_summary
from backend.services.supplier_service import get_supplier_performance

OPENAI_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_stockout_risks",
            "description": "Retrieve verified inventory snapshot and SKUs at risk of stockout.",
            "parameters": {
                "type": "object",
                "properties": {
                    "risk_level": {
                        "type": "string",
                        "enum": ["CRITICAL", "HIGH", "MEDIUM", "HEALTHY", "OVERSTOCKED"],
                        "description": "Optional filter for stockout risk level.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_replenishment_recommendations",
            "description": "Calculate deterministic reorder points, safety stock, and net order quantities respecting MOQ and pack multiples.",
            "parameters": {
                "type": "object",
                "properties": {
                    "priority": {
                        "type": "string",
                        "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW"],
                        "description": "Optional priority filter.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_demand_forecast",
            "description": "Run SMA, WMA, SES, and Holt's Linear Trend demand forecast for a specific SKU or the full portfolio.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sku_or_name": {
                        "type": "string",
                        "description": "Optional product SKU or partial name. Omit for portfolio summary.",
                    },
                    "horizon_days": {
                        "type": "integer",
                        "enum": [7, 14, 30],
                        "default": 30,
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_order_exceptions",
            "description": "Detect failed payments, orders paid >48h unfulfilled, delayed shipments, missing tracking IDs, delivery exceptions, and past EDD orders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "severity": {
                        "type": "string",
                        "enum": ["CRITICAL", "HIGH", "MEDIUM"],
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_review_insights",
            "description": "Retrieve NLP customer review sentiment distribution, complaint topics, and product complaint patterns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "default": 90,
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_supplier_performance",
            "description": "Retrieve supplier reliability scores, lead-time variance, delayed POs, and risk tiers.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_supplier_email",
            "description": "Create a supplier email in DRAFT status ONLY (never sent automatically). Requires human approval before sending.",
            "parameters": {
                "type": "object",
                "properties": {
                    "supplier_identifier": {
                        "type": "string",
                        "description": "Supplier code (e.g. SUP-NVO) or name keyword.",
                    },
                    "purpose": {
                        "type": "string",
                        "enum": ["replenishment", "delayed_po", "quality_complaint", "delivery_inquiry"],
                    },
                    "sku": {
                        "type": "string",
                        "description": "Optional related SKU.",
                    },
                    "context_note": {
                        "type": "string",
                        "description": "Optional operator context to append to draft.",
                    },
                },
                "required": ["supplier_identifier", "purpose"],
            },
        },
    },
]


def _resolve_supplier(db: Session, identifier: str | None) -> Supplier | None:
    if not identifier:
        return None
    q = identifier.strip().lower()
    sups = db.execute(select(Supplier)).scalars().all()
    for s in sups:
        if s.code.lower() == q:
            return s
    for s in sups:
        if q in s.name.lower() or q in s.code.lower():
            return s
    return None


def _resolve_product(db: Session, sku_or_name: str | None) -> Product | None:
    if not sku_or_name:
        return None
    q = sku_or_name.strip().lower()
    prods = db.execute(select(Product).where(Product.is_active.is_(True))).scalars().all()
    for p in prods:
        if p.sku.lower() == q:
            return p
    for p in prods:
        if q in p.sku.lower() or q in p.name.lower():
            return p
    return None


def execute_tool(
    db: Session,
    *,
    tool_name: str,
    arguments: dict[str, Any],
    actor: str = "ai_orchestrator",
    actor_role: str = "operator",
) -> dict[str, Any]:
    """Execute a registered safe tool and log it to the audit trail."""
    handlers: dict[str, Callable[[], dict[str, Any]]] = {
        "get_stockout_risks": lambda: _tool_stockout_risks(db, arguments.get("risk_level")),
        "get_replenishment_recommendations": lambda: _tool_replenishment(db, arguments.get("priority")),
        "get_demand_forecast": lambda: _tool_forecast(db, arguments.get("sku_or_name"), int(arguments.get("horizon_days", 30))),
        "get_order_exceptions": lambda: _tool_order_exceptions(db, arguments.get("severity")),
        "get_review_insights": lambda: _tool_review_insights(db, int(arguments.get("days", 90))),
        "get_supplier_performance": lambda: _tool_suppliers(db),
        "draft_supplier_email": lambda: _tool_draft_email(
            db,
            supplier_identifier=arguments.get("supplier_identifier"),
            purpose=arguments.get("purpose", "replenishment"),
            sku=arguments.get("sku"),
            context_note=arguments.get("context_note"),
            actor=actor,
            actor_role=actor_role,
        ),
    }

    if tool_name not in handlers:
        return {"error": f"Tool '{tool_name}' is not registered or not allowed."}

    try:
        result = handlers[tool_name]()
        log_audit_event(
            db,
            actor=actor,
            actor_role=actor_role,
            action="AI_TOOL_EXECUTED",
            entity_type="AI_TOOL",
            entity_id=tool_name,
            summary=f"AI tool '{tool_name}' executed safely with args {arguments}.",
            details={"tool": tool_name, "arguments": arguments},
            commit=True,
        )
        return result
    except Exception as exc:
        return {"error": str(exc)}


def _tool_stockout_risks(db: Session, risk_level: str | None) -> dict[str, Any]:
    snap = get_inventory_snapshot(db, risk_level=risk_level)
    at_risk = [
        i
        for i in snap["items"]
        if (risk_level is not None) or i["stockout_risk"] in {"CRITICAL", "HIGH"}
    ]
    return {
        "summary": snap["summary"],
        "at_risk_skus": at_risk[:12],
    }


def _tool_replenishment(db: Session, priority: str | None) -> dict[str, Any]:
    plan = compute_replenishment_plan(db, only_actionable=True)
    recs = plan["recommendations"]
    if priority:
        recs = [r for r in recs if r["priority"] == priority.upper()]
    return {
        "summary": plan["summary"],
        "recommendations": recs[:12],
    }


def _tool_forecast(db: Session, sku_or_name: str | None, horizon_days: int) -> dict[str, Any]:
    horizon = horizon_days if horizon_days in (7, 14, 30) else 30
    product = _resolve_product(db, sku_or_name)
    if product is not None:
        fc = get_product_forecast(db, product.id, horizon=horizon)
        # Keep payload concise for LLM / UI
        return {
            "scope": "single_sku",
            "sku": fc["sku"],
            "product_name": fc["product_name"],
            "horizon_days": horizon,
            "best_model": fc["best_model"],
            "best_model_label": fc["best_model_label"],
            "cold_start": fc["cold_start"],
            "trend_direction": fc["trend_direction"],
            "trend_pct": fc["trend_pct"],
            "avg_daily_forecast": fc["avg_daily_forecast"],
            "horizons_summary": fc["horizons_summary"],
            "model_comparison": fc["model_comparison"],
        }
    port = get_portfolio_forecast_summary(db, horizon=horizon)
    return {
        "scope": "portfolio",
        "horizon_days": horizon,
        "total_skus": port["total_skus"],
        "cold_start_skus": port["cold_start_skus"],
        "increasing_demand_skus": port["increasing_demand_skus"],
        "model_wins": port["model_wins"],
        "top_products": port["products"][:10],
    }


def _tool_order_exceptions(db: Session, severity: str | None) -> dict[str, Any]:
    exc = get_order_exceptions(db, severity=severity)
    return {
        "summary": exc["summary"],
        "exceptions": exc["exceptions"][:12],
    }


def _tool_review_insights(db: Session, days: int) -> dict[str, Any]:
    summary = get_review_intelligence_summary(db, days=max(7, min(365, days)))
    return {
        "total_reviews": summary["total_reviews"],
        "avg_rating": summary["avg_rating"],
        "positive_pct": summary["positive_pct"],
        "negative_pct": summary["negative_pct"],
        "sentiment_distribution": summary["sentiment_distribution"],
        "topic_counts": summary["topic_counts"],
        "top_problem_products": summary["product_complaint_patterns"][:8],
    }


def _tool_suppliers(db: Session) -> dict[str, Any]:
    sups = get_supplier_performance(db)
    return {
        "total_suppliers": len(sups),
        "at_risk_count": sum(1 for s in sups if s["risk_tier"] == "AT_RISK"),
        "suppliers": sups,
    }


def _tool_draft_email(
    db: Session,
    *,
    supplier_identifier: str | None,
    purpose: str,
    sku: str | None,
    context_note: str | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any]:
    supplier = _resolve_supplier(db, supplier_identifier)
    if supplier is None:
        # Pick the highest-risk / most relevant supplier deterministically
        sups = get_supplier_performance(db)
        if not sups:
            return {"error": "No suppliers found in database."}
        if purpose in {"delayed_po", "quality_complaint"}:
            supplier_id = sups[0]["supplier_id"]
        else:
            # Supplier with most urgent replenishment need
            plan = compute_replenishment_plan(db, only_actionable=True)
            if plan["recommendations"]:
                supplier_id = plan["recommendations"][0]["supplier_id"]
                if not sku:
                    sku = plan["recommendations"][0]["sku"]
            else:
                supplier_id = sups[0]["supplier_id"]
    else:
        supplier_id = supplier.id

    draft = generate_supplier_email_draft(
        db,
        supplier_id=supplier_id,
        purpose=purpose,
        sku=sku,
        context_note=context_note,
        generated_by=actor,
        actor_role=actor_role,
    )
    return {
        "draft_created": True,
        "safety_note": "Email saved as DRAFT only. Explicit operator approval is required before sending.",
        "draft": draft,
    }
