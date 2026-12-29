"""Main Streamlit Control Tower entry point."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

# Ensure project root is importable regardless of working directory
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from frontend.api_client import api_get
from frontend.theme import inject_theme_css
from frontend.views import (
    assistant,
    audit,
    executive,
    forecasting,
    inventory,
    orders,
    replenishment,
    reviews,
    settings,
    suppliers,
)

st.set_page_config(
    page_title="AI E-commerce Operations Control Tower",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Initialize session defaults
st.session_state.setdefault("theme_mode", "dark")
st.session_state.setdefault("user_role", os.getenv("DEFAULT_USER_ROLE", "manager"))
st.session_state.setdefault("operator_name", "control_tower_manager")
st.session_state.setdefault("api_base_url", os.getenv("BACKEND_API_URL", "http://localhost:8000"))

inject_theme_css(st.session_state["theme_mode"])

NAV_ITEMS = {
    "📊 Executive Overview": executive.render,
    "📦 Inventory Intelligence": inventory.render,
    "📈 Demand Forecasting": forecasting.render,
    "🛒 Replenishment Planning": replenishment.render,
    "🚚 Order Monitoring": orders.render,
    "💬 Customer Reviews": reviews.render,
    "🏭 Supplier Management": suppliers.render,
    "🤖 AI Operations Assistant": assistant.render,
    "🧾 Audit Logs": audit.render,
    "⚙️ Settings": settings.render,
}

with st.sidebar:
    st.markdown(
        """
        <div style="padding: 0.25rem 0 0.75rem 0;">
            <div style="font-size:1.15rem;font-weight:800;letter-spacing:-0.02em;">
                🛰️ Ops Control Tower
            </div>
            <div style="font-size:0.74rem;opacity:0.7;margin-top:0.15rem;">
                AI E-commerce Operations Agent
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    selection = st.radio(
        "Navigation",
        options=list(NAV_ITEMS.keys()),
        label_visibility="collapsed",
    )

    st.divider()

    # Compact theme + role controls in sidebar
    dark_on = st.toggle("Dark Mode", value=(st.session_state["theme_mode"] == "dark"))
    desired_theme = "dark" if dark_on else "light"
    if desired_theme != st.session_state["theme_mode"]:
        st.session_state["theme_mode"] = desired_theme
        st.rerun()

    roles = ["viewer", "operator", "manager", "admin"]
    st.session_state["user_role"] = st.selectbox(
        "Operator Role",
        options=roles,
        index=roles.index(st.session_state["user_role"]) if st.session_state["user_role"] in roles else 2,
    )

    health, herr = api_get("/health")
    if herr or not health:
        st.error("API: Offline", icon="🔴")
    else:
        ai_lbl = "OpenAI" if health.get("ai_mode") == "openai_tool_calling" else "Offline AI"
        st.success(f"API: Healthy · {ai_lbl}", icon="🟢")
        if health.get("demo_mode"):
            st.caption("Dataset: **DEMO DATA** (`is_demo=True`)")

NAV_ITEMS[selection]()
