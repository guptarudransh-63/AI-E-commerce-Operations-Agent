"""View 2: Intelligent Inventory Management."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.api_client import api_get, api_post
from frontend.theme import render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Inventory Intelligence",
        "Available Stock = max(0, Current Stock − Reserved Stock). Real-time risk, velocity, valuation & auditable adjustments.",
    )

    cats_data, _ = api_get("/api/v1/inventory/categories")
    categories = ["All"] + (cats_data.get("categories", []) if cats_data else [])

    f1, f2, f3, f4 = st.columns([1.4, 1.2, 1.2, 1.6])
    with f1:
        cat = st.selectbox("Category", categories)
    with f2:
        risk = st.selectbox("Stockout Risk", ["All", "CRITICAL", "HIGH", "MEDIUM", "HEALTHY", "OVERSTOCKED"])
    with f3:
        vel = st.selectbox("Velocity Class", ["All", "FAST_MOVING", "MEDIUM", "SLOW_MOVING"])
    with f4:
        search = st.text_input("Search SKU or Product Name", placeholder="e.g. EL-1001 or Earbuds")

    params = {}
    if cat != "All":
        params["category"] = cat
    if risk != "All":
        params["risk_level"] = risk
    if vel != "All":
        params["velocity"] = vel
    if search.strip():
        params["search"] = search.strip()

    with st.spinner("Loading inventory snapshot..."):
        data, err = api_get("/api/v1/inventory", params=params)
    if err:
        st.error(err)
        return
    if not data:
        return

    s = data["summary"]
    items = data["items"]

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card("Active SKUs", str(s["total_skus"]), f"{s['fast_moving_count']} Fast · {s['slow_moving_count']} Slow")
    with c2:
        render_kpi_card("Available Units", f"{s['total_available_units']:,}", f"On-hand {s['total_units']:,} − Res {s['total_reserved_units']:,}")
    with c3:
        render_kpi_card("Cost Valuation", f"${s['total_cost_value']:,.2f}", f"Retail ${s['total_retail_value']:,.0f}")
    with c4:
        render_kpi_card("Critical / High Risk", f"{s['critical_risk_count']} / {s['high_risk_count']}", "Needs attention", tone="danger" if s["critical_risk_count"] else "success")
    with c5:
        render_kpi_card("Low Stock SKUs", str(s["low_stock_count"]), f"{s['overstocked_count']} Overstocked", tone="warning" if s["low_stock_count"] else "success")

    tab1, tab2, tab3 = st.tabs(["Stock Monitor", "Auditable Stock Adjustment", "Inventory Movement Ledger"])

    with tab1:
        if not items:
            render_empty_state("No matching SKUs", "Try adjusting your category, risk, or search filters.")
        else:
            df = pd.DataFrame(items)
            c_l, c_r = st.columns([1.3, 1])
            with c_l:
                top_risk = df.head(12).copy()
                fig = px.bar(
                    top_risk,
                    x="sku",
                    y=["available_stock", "reserved_stock", "incoming_po_stock"],
                    barmode="group",
                    labels={"value": "Units", "variable": "Bucket"},
                    color_discrete_map={
                        "available_stock": "#6366F1",
                        "reserved_stock": "#F59E0B",
                        "incoming_po_stock": "#10B981",
                    },
                )
                st.plotly_chart(style_plotly_fig(fig, "Highest-Risk SKUs: Available vs Reserved vs Incoming PO", height=320), width="stretch")
            with c_r:
                fig_scat = px.scatter(
                    df,
                    x="avg_daily_demand",
                    y="available_stock",
                    size="inventory_cost_value",
                    color="stockout_risk",
                    hover_name="name",
                    hover_data=["sku", "days_of_cover", "velocity_class"],
                    color_discrete_map={
                        "CRITICAL": "#EF4444",
                        "HIGH": "#F97316",
                        "MEDIUM": "#F59E0B",
                        "HEALTHY": "#10B981",
                        "OVERSTOCKED": "#8B5CF6",
                    },
                )
                fig_scat.update_layout(xaxis_title="Avg Daily Demand", yaxis_title="Available Stock")
                st.plotly_chart(style_plotly_fig(fig_scat, "Demand Velocity vs Available Stock", height=320), width="stretch")

            display_cols = [
                "sku", "name", "category", "current_stock", "reserved_stock", "available_stock",
                "incoming_po_stock", "reorder_level", "avg_daily_demand", "days_of_cover",
                "stockout_risk", "velocity_class", "supplier_name", "supplier_lead_time_days",
                "inventory_cost_value",
            ]
            st.dataframe(
                df[display_cols].rename(
                    columns={
                        "sku": "SKU", "name": "Product", "category": "Category",
                        "current_stock": "Current", "reserved_stock": "Reserved",
                        "available_stock": "Available", "incoming_po_stock": "Incoming PO",
                        "reorder_level": "ROP", "avg_daily_demand": "Avg/Day",
                        "days_of_cover": "Cover (d)", "stockout_risk": "Risk",
                        "velocity_class": "Velocity", "supplier_name": "Supplier",
                        "supplier_lead_time_days": "Lead (d)", "inventory_cost_value": "Cost Val ($)",
                    }
                ),
                width="stretch",
                hide_index=True,
            )

    with tab2:
        st.caption("Requires **operator**, **manager**, or **admin** role. Every adjustment creates an immutable Movement & Audit Log entry.")
        all_data, _ = api_get("/api/v1/inventory")
        prod_opts = all_data.get("items", []) if all_data else []
        if prod_opts:
            with st.form("inv_adjust_form"):
                sel_label = st.selectbox(
                    "Product SKU",
                    options=prod_opts,
                    format_func=lambda x: f"{x['sku']} — {x['name']} (Curr: {x['current_stock']}, Res: {x['reserved_stock']}, Avail: {x['available_stock']})",
                )
                ac1, ac2 = st.columns(2)
                with ac1:
                    mtype = st.selectbox("Movement Type", ["ADJUSTMENT", "RECEIPT", "RETURN", "DAMAGE", "RESERVE", "RELEASE"])
                with ac2:
                    delta = st.number_input("Quantity Delta (use negative for deductions)", value=10, step=1)
                reason = st.text_input("Audit Reason (required)", placeholder="e.g. Cycle count reconciliation Q4")
                submitted = st.form_submit_button("Submit Auditable Adjustment", type="primary")
                if submitted:
                    if not reason.strip() or len(reason.strip()) < 3:
                        st.warning("Please provide a clear reason (minimum 3 characters).")
                    else:
                        res, aerr = api_post(
                            "/api/v1/inventory/adjust",
                            {
                                "product_id": sel_label["product_id"],
                                "movement_type": mtype,
                                "quantity_delta": int(delta),
                                "reason": reason.strip(),
                            },
                        )
                        if aerr:
                            st.error(aerr)
                        else:
                            st.success(
                                f"Recorded {res['movement_type']} {res['quantity_delta']:+d} for {res['sku']}. "
                                f"New Current: {res['new_stock']} | Available: {res['available_stock']}"
                            )
                            st.rerun()

    with tab3:
        mov_data, merr = api_get("/api/v1/inventory/movements", params={"limit": 150})
        if merr:
            st.error(merr)
        elif mov_data and mov_data.get("movements"):
            mdf = pd.DataFrame(mov_data["movements"])
            st.dataframe(
                mdf[["created_at", "sku", "movement_type", "quantity_delta", "previous_stock", "new_stock", "reference_id", "actor", "reason", "is_demo"]],
                width="stretch",
                hide_index=True,
            )
        else:
            render_empty_state("No movements recorded", "Inventory adjustments and receipts will appear here.")
