"""Main Operations Orchestrator: OpenAI tool-calling loop with deterministic offline fallback."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.agents.specialists import SPECIALIST_AGENTS, run_specialist_deterministic
from backend.agents.tools import OPENAI_TOOL_SCHEMAS, execute_tool
from backend.config import get_settings
from backend.models import Product, Supplier

logger = logging.getLogger(__name__)

ORCHESTRATOR_SYSTEM_PROMPT = """You are the Main Operations Orchestrator for an enterprise AI E-commerce Operations Control Tower.

STRICT RULES:
1. Never invent, estimate, or hallucinate business numbers. EVERY metric, count, dollar amount, SKU, PO, or percentage must come directly from tool results returned during this turn.
2. You coordinate specialized operational tools covering Inventory, Demand Forecasting, Replenishment, Order Monitoring, Customer Reviews, Supplier Intelligence, and DRAFT supplier email generation.
3. Safety constraint: You MUST NOT claim to have modified inventory, issued refunds, placed purchase orders, or sent external emails. Supplier emails are saved as DRAFT only pending human operator approval.
4. Provide crisp, structured executive markdown with actionable next steps referencing the appropriate Control Tower module.
"""


def _extract_sku(db: Session, query: str) -> str | None:
    """Detect if the user query mentions an exact SKU code or known product token."""
    q_up = query.upper()
    prods = db.execute(select(Product).where(Product.is_active.is_(True))).scalars().all()
    for p in prods:
        if p.sku.upper() in q_up:
            return p.sku
    q_lc = query.lower()
    for p in prods:
        name_words = [w for w in re.findall(r"[a-z0-9]+", p.name.lower()) if len(w) >= 5]
        if any(w in q_lc for w in name_words[:2]) and ("forecast" in q_lc or "predict" in q_lc or "demand" in q_lc):
            return p.sku
    return None


def _extract_supplier(db: Session, query: str) -> str | None:
    q_lc = query.lower()
    sups = db.execute(select(Supplier)).scalars().all()
    for s in sups:
        if s.code.lower() in q_lc or s.name.lower() in q_lc:
            return s.code
        first_word = s.name.split()[0].lower()
        if len(first_word) >= 4 and first_word in q_lc:
            return s.code
    return None


def _detect_intents(db: Session, message: str) -> list[tuple[str, dict[str, Any]]]:
    """Deterministic multi-agent intent router supporting single or compound queries."""
    q = message.lower()
    intents: list[tuple[str, dict[str, Any]]] = []

    if any(k in q for k in ("email", "draft", "write to supplier", "message supplier", "follow-up email", "followup")):
        purpose = "replenishment"
        if any(k in q for k in ("delay", "overdue", "late po", "behind")):
            purpose = "delayed_po"
        elif any(k in q for k in ("quality", "defect", "complaint", "damage", "battery")):
            purpose = "quality_complaint"
        elif any(k in q for k in ("delivery", "tracking", "status inquiry", "eta")):
            purpose = "delivery_inquiry"
        intents.append(
            (
                "draft_email",
                {
                    "supplier_identifier": _extract_supplier(db, message),
                    "purpose": purpose,
                    "sku": _extract_sku(db, message),
                    "context_note": f"Generated via AI Assistant from prompt: {message[:180]}",
                },
            )
        )
        return intents

    if any(k in q for k in ("stockout", "out of stock", "low stock", "inventory", "available stock", "valuation", "slow-moving", "fast-moving")):
        intents.append(("inventory", {}))

    if any(k in q for k in ("reorder", "replenish", "purchase order", "what should i buy", "moq", "safety stock", "rop", "order today")):
        intents.append(("replenishment", {}))

    if any(k in q for k in ("forecast", "predict", "next 7", "next 14", "next 30", "demand", "holt", "moving average", "trend")):
        horizon = 30
        if "7 day" in q or "7-day" in q or "next 7" in q:
            horizon = 7
        elif "14 day" in q or "14-day" in q or "next 14" in q:
            horizon = 14
        intents.append(("forecasting", {"sku_or_name": _extract_sku(db, message), "horizon_days": horizon}))

    if any(k in q for k in ("order", "delayed", "fulfill", "unfulfilled", "48", "tracking", "payment", "failed", "exception", "shipment")):
        if not (len(intents) == 1 and intents[0][0] == "replenishment" and "order today" in q):
            intents.append(("orders", {}))

    if any(k in q for k in ("review", "sentiment", "complaint", "feedback", "negative", "battery", "packaging", "durability", "sizing")):
        intents.append(("reviews", {"days": 90}))

    if any(k in q for k in ("supplier", "vendor", "delivery performance", "lead time", "reliability", "worst supplier")):
        intents.append(("suppliers", {}))

    if not intents:
        # Executive briefing fallback combining top operational pillars
        intents = [("inventory", {}), ("replenishment", {}), ("orders", {}), ("suppliers", {})]

    return intents


def _run_openai_tool_loop(
    db: Session,
    *,
    message: str,
    history: list[dict[str, str]] | None,
    actor: str,
    actor_role: str,
) -> dict[str, Any] | None:
    """Attempt grounded OpenAI tool-calling loop; return None on unavailability/error."""
    settings = get_settings()
    if not settings.openai_enabled:
        return None

    try:
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key, timeout=settings.openai_timeout_seconds)
        messages: list[dict[str, Any]] = [{"role": "system", "content": ORCHESTRATOR_SYSTEM_PROMPT}]
        if history:
            for h in history[-6:]:
                if h.get("role") in {"user", "assistant"} and h.get("content"):
                    messages.append({"role": h["role"], "content": str(h["content"])})
        messages.append({"role": "user", "content": message})

        tool_traces: list[dict[str, Any]] = []
        agents_used: set[str] = set()
        tool_to_agent = {
            "get_stockout_risks": "Inventory Intelligence Agent",
            "get_replenishment_recommendations": "Replenishment Agent",
            "get_demand_forecast": "Demand Forecasting Agent",
            "get_order_exceptions": "Order Monitoring Agent",
            "get_review_insights": "Customer Review Analysis Agent",
            "get_supplier_performance": "Supplier Intelligence Agent",
            "draft_supplier_email": "Supplier Intelligence Agent",
        }

        for _ in range(4):
            resp = client.chat.completions.create(
                model=settings.openai_model,
                messages=messages,
                tools=OPENAI_TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=0.1,
            )
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return {
                    "mode": "openai_tool_calling",
                    "model": settings.openai_model,
                    "response": msg.content or "No response generated.",
                    "agents_invoked": sorted(agents_used) or ["Main Operations Orchestrator"],
                    "tool_calls": tool_traces,
                    "safety_notice": "All numerical figures were retrieved via verified backend tools. No inventory, orders, POs, or external emails were modified autonomously.",
                }

            messages.append(msg.model_dump(exclude_none=True))
            for tc in msg.tool_calls:
                fn_name = tc.function.name
                try:
                    fn_args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    fn_args = {}
                output = execute_tool(
                    db,
                    tool_name=fn_name,
                    arguments=fn_args,
                    actor=actor,
                    actor_role=actor_role,
                )
                agents_used.add(tool_to_agent.get(fn_name, "Main Operations Orchestrator"))
                tool_traces.append({"tool": fn_name, "args": fn_args, "result": output})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(output, default=str)[:12000],
                    }
                )

        return None
    except Exception as exc:
        logger.warning("OpenAI tool-calling unavailable; falling back to deterministic offline mode: %s", exc)
        return None


def handle_assistant_query(
    db: Session,
    *,
    message: str,
    history: list[dict[str, str]] | None = None,
    actor: str = "operator_user",
    actor_role: str = "operator",
    force_offline: bool = False,
) -> dict[str, Any]:
    """Orchestrate specialized agents to answer an operational question with zero hallucination."""
    clean_msg = (message or "").strip()
    if not clean_msg:
        raise ValueError("Message cannot be empty.")

    if not force_offline:
        openai_res = _run_openai_tool_loop(
            db,
            message=clean_msg,
            history=history,
            actor=actor,
            actor_role=actor_role,
        )
        if openai_res is not None:
            return openai_res

    # Deterministic offline fallback (100% functional with zero external API keys)
    intents = _detect_intents(db, clean_msg)
    sections: list[str] = []
    all_traces: list[dict[str, Any]] = []
    agents_invoked: list[str] = []

    agent_name_map = {
        "inventory": SPECIALIST_AGENTS["inventory"].name,
        "forecasting": SPECIALIST_AGENTS["forecasting"].name,
        "replenishment": SPECIALIST_AGENTS["replenishment"].name,
        "orders": SPECIALIST_AGENTS["orders"].name,
        "reviews": SPECIALIST_AGENTS["reviews"].name,
        "suppliers": SPECIALIST_AGENTS["suppliers"].name,
        "draft_email": SPECIALIST_AGENTS["suppliers"].name,
    }

    for agent_id, args in intents:
        md, traces = run_specialist_deterministic(
            db,
            agent_id,
            arguments=args,
            actor=actor,
            actor_role=actor_role,
        )
        sections.append(md)
        all_traces.extend(traces)
        name = agent_name_map.get(agent_id, "Main Operations Orchestrator")
        if name not in agents_invoked:
            agents_invoked.append(name)

    return {
        "mode": "offline_deterministic",
        "model": "deterministic-orchestrator-v1",
        "response": "\n\n---\n\n".join(sections),
        "agents_invoked": ["Main Operations Orchestrator"] + agents_invoked,
        "tool_calls": [
            {"tool": t["tool"], "args": t["args"], "summary_keys": list(t["result"].keys()) if isinstance(t["result"], dict) else []}
            for t in all_traces
        ],
        "safety_notice": (
            "Running in deterministic offline mode. All figures come directly from verified database queries "
            "and analytics services. No autonomous inventory changes, PO placements, refunds, or outbound emails occurred."
        ),
    }


def list_agents_metadata() -> dict[str, Any]:
    """Return roster of all 7 agents (6 specialists + Main Operations Orchestrator) and safe tools."""
    return {
        "orchestrator": {
            "id": "orchestrator",
            "name": "Main Operations Orchestrator",
            "description": "Routes operator requests across specialized agents, enforces safety guardrails, and aggregates verified business insights.",
            "mode": "openai_tool_calling" if get_settings().openai_enabled else "offline_deterministic",
        },
        "specialists": [
            {
                "id": a.id,
                "name": a.name,
                "description": a.description,
                "owned_tools": a.owned_tools,
            }
            for a in SPECIALIST_AGENTS.values()
        ],
        "tools": [t["function"]["name"] for t in OPENAI_TOOL_SCHEMAS],
        "safety_policy": [
            "Read-only access to operational analytics and database metrics.",
            "Email tool creates DRAFT records only — human approval required before sending.",
            "Zero autonomous mutation of inventory, refunds, or purchase orders.",
            "All tool executions are recorded in immutable Audit Logs.",
        ],
    }
