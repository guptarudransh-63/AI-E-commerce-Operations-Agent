"""View 10: Control Tower Settings, Security & Demo Data Management."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import api_get, api_post, get_api_base_url
from frontend.theme import render_kpi_card, render_page_header


def render() -> None:
    render_page_header(
        "Settings",
        "Environment status, role-based access simulation, backend API configuration, and repeatable demo data controls.",
    )

    health, err = api_get("/health")
    c1, c2, c3, c4 = st.columns(4)
    if err:
        st.error(err)
    elif health:
        with c1:
            render_kpi_card("Backend Status", health["status"].upper(), f"v{health['version']}", tone="success" if health["database_connected"] else "danger")
        with c2:
            render_kpi_card("Database Dialect", health["database_dialect"].upper(), f"{health['product_count']} SKUs loaded")
        with c3:
            render_kpi_card("AI Engine Mode", "OpenAI" if health["ai_mode"] == "openai_tool_calling" else "Offline", health["ai_mode"], tone="accent")
        with c4:
            render_kpi_card("Environment", health["environment"].upper(), f"Demo Mode: {health['demo_mode']}")

    st.markdown('<div class="ct-section-title">Session & RBAC Identity</div>', unsafe_allow_html=True)
    col1, col2 = st.columns(2)
    with col1:
        api_url = st.text_input("FastAPI Backend URL", value=get_api_base_url())
        st.session_state["api_base_url"] = api_url
        api_token = st.text_input("Optional X-API-Key Token", value=st.session_state.get("api_access_token", ""), type="password")
        st.session_state["api_access_token"] = api_token
    with col2:
        op_name = st.text_input("Operator Display Name", value=st.session_state.get("operator_name", "control_tower_manager"))
        st.session_state["operator_name"] = op_name
        roles = ["viewer", "operator", "manager", "admin"]
        cur_role = st.session_state.get("user_role", "manager")
        new_role = st.selectbox("Active Session Role (RBAC)", roles, index=roles.index(cur_role) if cur_role in roles else 2)
        st.session_state["user_role"] = new_role

    st.markdown(
        """
        **Role Permission Matrix:**
        - `viewer` — Read-only dashboards, analytics, and AI queries.
        - `operator` — Inventory adjustments, recommendation sync, email draft creation/editing, alert updates.
        - `manager` — Approve/reject replenishment recommendations (creates POs), advance PO statuses, approve/reject supplier email drafts.
        - `admin` — Full control including repeatable demo data re-seeding.
        """
    )

    st.markdown('<div class="ct-section-title">Appearance & Demo Data</div>', unsafe_allow_html=True)
    a1, a2 = st.columns(2)
    with a1:
        theme = st.radio(
            "Interface Theme",
            options=["dark", "light"],
            index=0 if st.session_state.get("theme_mode", "dark") == "dark" else 1,
            horizontal=True,
            format_func=lambda t: "Dark Control Tower" if t == "dark" else "Light Enterprise",
        )
        if theme != st.session_state.get("theme_mode"):
            st.session_state["theme_mode"] = theme
            st.rerun()
    with a2:
        st.caption("Running demo seed is 100% idempotent — existing records will never be duplicated.")
        if st.button("Run Idempotent Demo Seed (Admin)", type="primary"):
            res, serr = api_post("/api/v1/audit/seed-demo")
            if serr:
                st.error(serr)
            else:
                st.success(f"Seed complete: {res['created']}")
                st.rerun()

    st.markdown('<div class="ct-section-title">API Documentation</div>', unsafe_allow_html=True)
    st.markdown(
        f"- Swagger Interactive Docs: [{get_api_base_url().rstrip('/')}/docs]({get_api_base_url().rstrip('/')}/docs)\n"
        f"- ReDoc Schema Docs: [{get_api_base_url().rstrip('/')}/redoc]({get_api_base_url().rstrip('/')}/redoc)"
    )
