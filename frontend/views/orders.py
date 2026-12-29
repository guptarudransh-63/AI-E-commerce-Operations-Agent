"""View 5: Order Fulfillment Monitoring & Exception Queue."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.api_client import api_get
from frontend.theme import render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Order Monitoring",
        "Automated detection for failed payments, paid >48h unfulfilled orders, delayed shipments, missing tracking IDs, delivery exceptions & past EDD.",
    )

    tab1, tab2 = st.tabs(["Fulfillment Exception Monitor", "All Customer Orders"])

    with tab1:
        f1, f2 = st.columns([1.2, 1.5])
        with f1:
            sev = st.selectbox("Severity Filter", ["All", "CRITICAL", "HIGH", "MEDIUM"])
        with f2:
            etype = st.selectbox(
                "Exception Type",
                [
                    "All", "FAILED_PAYMENT", "UNFULFILLED_OVER_48H", "DELAYED_SHIPMENT",
                    "MISSING_TRACKING_ID", "DELIVERY_EXCEPTION", "PAST_EXPECTED_DELIVERY",
                ],
            )
        params = {}
        if sev != "All":
            params["severity"] = sev
        if etype != "All":
            params["exception_type"] = etype

        data, err = api_get("/api/v1/orders/exceptions", params=params)
        if err:
            st.error(err)
            return

        s = data["summary"]
        excs = data["exceptions"]

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            render_kpi_card("Total Exceptions", str(s["total_exceptions"]), f"{s['affected_orders']} affected orders", tone="danger" if s["total_exceptions"] else "success")
        with c2:
            render_kpi_card("CRITICAL", str(s["critical_count"]), "Immediate SLA breach", tone="danger" if s["critical_count"] else "success")
        with c3:
            render_kpi_card("HIGH", str(s["high_count"]), "Escalate today", tone="warning" if s["high_count"] else "success")
        with c4:
            render_kpi_card("MEDIUM", str(s["medium_count"]), "Monitor & sync")

        if s["by_type"]:
            type_df = pd.DataFrame([{"Type": k, "Count": v} for k, v in s["by_type"].items()])
            fig = px.bar(type_df, x="Type", y="Count", color="Count", color_continuous_scale="OrRd", text_auto=True)
            fig.update_layout(coloraxis_showscale=False, xaxis_title="", yaxis_title="Exceptions")
            st.plotly_chart(style_plotly_fig(fig, "Exceptions by Category", height=290), width="stretch")

        if not excs:
            render_empty_state("No fulfillment exceptions", "All orders satisfy SLA and carrier tracking checks.")
        else:
            df = pd.DataFrame(excs)
            st.dataframe(
                df[[
                    "severity", "exception_type", "order_number", "customer_name", "region",
                    "payment_status", "fulfillment_status", "tracking_id", "age_hours",
                    "total_amount", "summary", "recommended_action",
                ]],
                width="stretch",
                hide_index=True,
            )

    with tab2:
        pf1, pf2 = st.columns(2)
        with pf1:
            pstat = st.selectbox("Payment Status", ["All", "PAID", "PENDING", "FAILED", "REFUNDED"])
        with pf2:
            fstat = st.selectbox("Fulfillment Status", ["All", "UNFULFILLED", "PROCESSING", "SHIPPED", "IN_TRANSIT", "DELIVERED", "EXCEPTION", "CANCELLED"])
        op = {"limit": 200}
        if pstat != "All":
            op["payment_status"] = pstat
        if fstat != "All":
            op["fulfillment_status"] = fstat
        odata, oerr = api_get("/api/v1/orders", params=op)
        if oerr:
            st.error(oerr)
            return
        orders = odata.get("orders", []) if odata else []
        if orders:
            st.dataframe(
                pd.DataFrame(orders)[[
                    "order_number", "customer_name", "region", "payment_status",
                    "fulfillment_status", "carrier", "tracking_id", "item_count",
                    "total_amount", "ordered_at", "expected_delivery_date", "is_demo",
                ]],
                width="stretch",
                hide_index=True,
            )
        else:
            render_empty_state("No matching orders", "Try clearing status filters.")
