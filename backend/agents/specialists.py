"""Six specialized operational AI agents backed by verified deterministic tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from backend.agents.tools import execute_tool


@dataclass(frozen=True)
class SpecialistAgent:
    id: str
    name: str
    description: str
    owned_tools: list[str]
    system_prompt: str


SPECIALIST_AGENTS: dict[str, SpecialistAgent] = {
    "inventory": SpecialistAgent(
        id="inventory",
        name="Inventory Intelligence Agent",
        description="Monitors stock levels, reserved/available inventory, stockout risk, velocity, and valuation.",
        owned_tools=["get_stockout_risks"],
        system_prompt="Report verified available stock, stockout risk, days of cover, and inventory valuation. Never invent numbers.",
    ),
    "forecasting": SpecialistAgent(
        id="forecasting",
        name="Demand Forecasting Agent",
        description="Compares SMA, WMA, SES, and Holt's Linear Trend models across 7/14/30-day horizons with MAE/RMSE/MAPE.",
        owned_tools=["get_demand_forecast"],
        system_prompt="Report model comparison metrics, selected best model, demand trend, and cold-start flags directly from forecast output.",
    ),
    "replenishment": SpecialistAgent(
        id="replenishment",
        name="Replenishment Agent",
        description="Computes reorder points, safety stock, net order quantities, MOQ, and packaging multiples.",
        owned_tools=["get_replenishment_recommendations", "draft_supplier_email"],
        system_prompt="Recommend prioritized purchase quantities with ROP/MOQ rationale. Never auto-place purchase orders.",
    ),
    "orders": SpecialistAgent(
        id="orders",
        name="Order Monitoring Agent",
        description="Detects failed payments, paid >48h unfulfilled orders, delayed shipments, missing tracking, and exceptions.",
        owned_tools=["get_order_exceptions"],
        system_prompt="Surface fulfillment exceptions ranked by severity with clear operational remediation steps.",
    ),
    "reviews": SpecialistAgent(
        id="reviews",
        name="Customer Review Analysis Agent",
        description="Analyzes sentiment polarity and detects complaint themes (packaging, battery, durability, delivery, sizing).",
        owned_tools=["get_review_insights"],
        system_prompt="Summarize sentiment distributions, top complaint themes, and affected SKUs strictly from verified NLP outputs.",
    ),
    "suppliers": SpecialistAgent(
        id="suppliers",
        name="Supplier Intelligence Agent",
        description="Tracks supplier lead-time variance, reliability scores, delayed POs, and drafts supplier communications.",
        owned_tools=["get_supplier_performance", "draft_supplier_email"],
        system_prompt="Evaluate supplier reliability objectively and draft DRAFT-only supplier emails when requested.",
    ),
}


def run_specialist_deterministic(
    db: Session,
    agent_id: str,
    *,
    arguments: dict[str, Any] | None = None,
    actor: str = "ai_orchestrator",
    actor_role: str = "operator",
) -> tuple[str, list[dict[str, Any]]]:
    """Execute a specialist agent deterministically and return grounded markdown + tool traces."""
    args = arguments or {}
    traces: list[dict[str, Any]] = []

    if agent_id == "inventory":
        res = execute_tool(db, tool_name="get_stockout_risks", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_stockout_risks", "args": args, "result": res})
        s = res["summary"]
        skus = res["at_risk_skus"]
        lines = [
            f"### Inventory Intelligence Summary",
            f"- **Total SKUs:** {s['total_skus']} | **Units On Hand:** {s['total_units']:,} | **Available:** {s['total_available_units']:,}",
            f"- **Valuation (Cost / Retail):** ${s['total_cost_value']:,.2f} / ${s['total_retail_value']:,.2f}",
            f"- **Stockout Risk:** {s['critical_risk_count']} CRITICAL, {s['high_risk_count']} HIGH, {s['medium_risk_count']} MEDIUM",
            "",
            "**Top At-Risk SKUs:**",
        ]
        for i in skus[:8]:
            lines.append(
                f"- `{i['sku']}` **{i['name']}** — **{i['stockout_risk']}** | Avail: `{i['available_stock']}` "
                f"(Curr {i['current_stock']} − Res {i['reserved_stock']}) | Incoming PO: `{i['incoming_po_stock']}` "
                f"| Cover: `{i['days_of_cover']}d` vs Lead Time `{i['supplier_lead_time_days']}d`"
            )
        return "\n".join(lines), traces

    if agent_id == "replenishment":
        res = execute_tool(db, tool_name="get_replenishment_recommendations", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_replenishment_recommendations", "args": args, "result": res})
        s = res["summary"]
        recs = res["recommendations"]
        lines = [
            "### Replenishment Plan (Human Approval Required)",
            f"- **Actionable SKUs:** {s['actionable_count']} ({s['critical_count']} CRITICAL, {s['high_count']} HIGH, {s['medium_count']} MEDIUM)",
            f"- **Estimated Replenishment Spend:** **${s['estimated_total_spend']:,.2f}**",
            "",
            "**Priority Reorder Recommendations:**",
        ]
        for r in recs[:8]:
            lines.append(
                f"- `{r['sku']}` **{r['product_name']}** [{r['priority']}] — Order **{r['recommended_order_qty']} units** "
                f"(${r['estimated_cost']:,.2f}) from *{r['supplier_name']}* | Avail `{r['available_stock']}` "
                f"| Incoming `{r['incoming_po_stock']}` | ROP `{r['reorder_point']}` | MOQ `{r['min_order_qty']}` / Pack `{r['pack_multiple']}`"
            )
        lines.append("\n> *Safety check:* No purchase order has been placed. Approve recommendations in **Replenishment Planning**.")
        return "\n".join(lines), traces

    if agent_id == "forecasting":
        res = execute_tool(db, tool_name="get_demand_forecast", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_demand_forecast", "args": args, "result": res})
        if res.get("scope") == "single_sku":
            lines = [
                f"### Demand Forecast: `{res['sku']}` — {res['product_name']} ({res['horizon_days']}d)",
                f"- **Selected Best Model:** {res['best_model_label']} (`{res['best_model']}`)",
                f"- **Cold-Start Fallback:** {'Yes' if res['cold_start'] else 'No'}",
                f"- **Projected Demand:** 7d `{res['horizons_summary']['7']}` | 14d `{res['horizons_summary']['14']}` | 30d `{res['horizons_summary']['30']}` units",
                f"- **Trend:** {res['trend_direction']} ({res['trend_pct']:+.1f}%)",
                "",
                "**Model Comparison:**",
            ]
            for m in res["model_comparison"]:
                mape_str = f"{m['mape']:.1f}%" if m["mape"] is not None else "N/A"
                lines.append(f"- `{m['model']}` — RMSE: `{m['rmse']}` | MAE: `{m['mae']}` | MAPE: `{mape_str}` | Total: `{m['forecast_total']}`")
            return "\n".join(lines), traces

        lines = [
            f"### Portfolio Demand Forecast ({res['horizon_days']}-Day Horizon)",
            f"- **SKUs Evaluated:** {res['total_skus']} | **Increasing Trend:** {res['increasing_demand_skus']} | **Cold-Start SKUs:** {res['cold_start_skus']}",
            f"- **Winning Model Breakdown:** {res['model_wins']}",
            "",
            "**Top Projected Demand SKUs (30d):**",
        ]
        for p in res["top_products"][:8]:
            lines.append(
                f"- `{p['sku']}` **{p['product_name']}** — 7d: `{p['forecast_7d']}` | 14d: `{p['forecast_14d']}` | "
                f"30d: **`{p['forecast_30d']}`** | Model: `{p['best_model']}` | Trend: `{p['trend_direction']}` ({p['trend_pct']:+.1f}%)"
            )
        return "\n".join(lines), traces

    if agent_id == "orders":
        res = execute_tool(db, tool_name="get_order_exceptions", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_order_exceptions", "args": args, "result": res})
        s = res["summary"]
        lines = [
            "### Order Fulfillment Exception Monitor",
            f"- **Total Exceptions:** {s['total_exceptions']} across **{s['affected_orders']}** orders "
            f"({s['critical_count']} CRITICAL, {s['high_count']} HIGH, {s['medium_count']} MEDIUM)",
            f"- **Breakdown:** {s['by_type']}",
            "",
            "**Top Priority Exceptions:**",
        ]
        for e in res["exceptions"][:8]:
            lines.append(
                f"- `{e['order_number']}` [{e['severity']}] **{e['exception_type']}** — {e['summary']} "
                f"*Action:* {e['recommended_action']}"
            )
        return "\n".join(lines), traces

    if agent_id == "reviews":
        res = execute_tool(db, tool_name="get_review_insights", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_review_insights", "args": args, "result": res})
        lines = [
            "### Customer Review Intelligence",
            f"- **Total Reviews:** {res['total_reviews']} | **Avg Rating:** `{res['avg_rating']}/5`",
            f"- **Sentiment:** {res['positive_pct']}% Positive | {res['negative_pct']}% Negative | {res['sentiment_distribution']}",
            "",
            "**Recurring Complaint Topics:**",
        ]
        for t in res["topic_counts"]:
            lines.append(f"- **{t['label']}:** `{t['count']}` mentions ({t['share_pct']}%)")
        lines.append("\n**Products with Most Negative Feedback:**")
        for p in res["top_problem_products"][:5]:
            if p["negative_count"] > 0:
                lines.append(
                    f"- `{p['sku']}` **{p['product_name']}** — `{p['negative_count']}` negative "
                    f"({p['negative_rate_pct']}%) | Avg `{p['avg_rating']}/5` | Themes: {', '.join(p['top_topics'])}"
                )
        return "\n".join(lines), traces

    if agent_id == "suppliers":
        res = execute_tool(db, tool_name="get_supplier_performance", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "get_supplier_performance", "args": args, "result": res})
        lines = [
            "### Supplier Performance & Reliability",
            f"- **Total Suppliers:** {res['total_suppliers']} | **At-Risk Vendors:** {res['at_risk_count']}",
            "",
            "**Ranked Worst to Best Reliability:**",
        ]
        for s in res["suppliers"]:
            lines.append(
                f"- `{s['code']}` **{s['name']}** [{s['risk_tier']}] — Score: **`{s['reliability_score']}/100`** | "
                f"On-Time: `{s['on_time_delivery_pct']}%` | Lead Variance: `{s['lead_time_variance_days']:+.1f}d` | "
                f"Delayed POs: `{s['delayed_pos']}` | Neg Reviews: `{s['negative_review_pct']}%`"
            )
        return "\n".join(lines), traces

    if agent_id == "draft_email":
        res = execute_tool(db, tool_name="draft_supplier_email", arguments=args, actor=actor, actor_role=actor_role)
        traces.append({"tool": "draft_supplier_email", "args": args, "result": res})
        if res.get("error"):
            return f"Unable to create draft: {res['error']}", traces
        d = res["draft"]
        lines = [
            f"### Supplier Email Draft Created (`DRAFT` Only)",
            f"- **Draft ID:** `#{d['id']}` | **To:** {d['supplier_name']} (`{d['recipient_email']}`)",
            f"- **Purpose:** `{d['purpose']}` | **Status:** **`{d['status']}`**",
            f"- **Subject:** {d['subject']}",
            "",
            "```text",
            d["body"],
            "```",
            "",
            "> *Safety guarantee:* Saved as **DRAFT** only. It will not be sent until approved by an authorized operator in **Supplier Management**.",
        ]
        return "\n".join(lines), traces

    return "Unknown specialist agent requested.", traces
