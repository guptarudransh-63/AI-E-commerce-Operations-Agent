"""View 9: Immutable Audit Logs & Alerts History."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import api_get, api_patch
from frontend.theme import render_empty_state, render_kpi_card, render_page_header


def render() -> None:
    render_page_header(
        "Audit Logs",
        "Complete immutable audit trail covering inventory adjustments, approvals, PO updates, email drafts, and AI tool executions.",
    )

    tab1, tab2 = st.tabs(["Audit Event Trail", "Operational Alerts Center"])

    with tab1:
        f1, f2, f3 = st.columns([1.4, 1.4, 1])
        with f1:
            etype = st.selectbox(
                "Entity Type",
                ["All", "PRODUCT", "RECOMMENDATION", "PURCHASE_ORDER", "EMAIL_DRAFT", "ALERT", "AI_TOOL", "REVIEW", "DATABASE"],
            )
        with f2:
            actor = st.text_input("Filter by Actor", placeholder="e.g. control_tower_manager")
        with f3:
            limit = st.selectbox("Max Rows", [50, 100, 200, 500], index=2)

        params = {"limit": limit}
        if etype != "All":
            params["entity_type"] = etype
        if actor.strip():
            params["actor"] = actor.strip()

        data, err = api_get("/api/v1/audit/logs", params=params)
        if err:
            st.error(err)
            return
        logs = data.get("logs", []) if data else []
        render_kpi_card("Events Loaded", str(len(logs)), "Ordered newest first")
        st.write("")
        if not logs:
            render_empty_state("No audit events", "Operational actions and AI tool executions will appear here.")
        else:
            df = pd.DataFrame(logs)
            st.dataframe(
                df[["created_at", "actor", "actor_role", "action", "entity_type", "entity_id", "status", "summary"]],
                width="stretch",
                hide_index=True,
            )

    with tab2:
        ac1, ac2 = st.columns([1.5, 4])
        with ac1:
            astat = st.selectbox("Alert Status", ["All", "OPEN", "ACKNOWLEDGED", "RESOLVED"])
        with ac2:
            st.write("")
            if st.button("Rescan & Sync Operational Alerts", icon="🔄"):
                api_get("/api/v1/audit/alerts", params={"refresh": True})
                st.rerun()
        ap = {}
        if astat != "All":
            ap["status"] = astat
        adata, aerr = api_get("/api/v1/audit/alerts", params=ap)
        if aerr:
            st.error(aerr)
            return
        alerts = adata.get("alerts", []) if adata else []
        if not alerts:
            render_empty_state("No alerts", "No operational alerts match this filter.")
        else:
            st.dataframe(
                pd.DataFrame(alerts)[[
                    "severity", "status", "alert_type", "title", "message",
                    "entity_type", "entity_id", "recommended_action", "resolved_by",
                ]],
                width="stretch",
                hide_index=True,
            )
            open_list = [a for a in alerts if a["status"] != "RESOLVED"]
            if open_list:
                sel = st.selectbox("Update Alert Status", open_list, format_func=lambda x: f"[{x['severity']}] {x['title']} ({x['status']})")
                b1, b2 = st.columns(2)
                with b1:
                    if st.button("Mark ACKNOWLEDGED", width="stretch"):
                        _, perr = api_patch(f"/api/v1/audit/alerts/{sel['id']}", {"status": "ACKNOWLEDGED"})
                        if perr:
                            st.error(perr)
                        else:
                            st.success("Alert acknowledged.")
                            st.rerun()
                with b2:
                    if st.button("Mark RESOLVED", type="primary", width="stretch"):
                        _, perr = api_patch(f"/api/v1/audit/alerts/{sel['id']}", {"status": "RESOLVED"})
                        if perr:
                            st.error(perr)
                        else:
                            st.success("Alert resolved.")
                            st.rerun()
