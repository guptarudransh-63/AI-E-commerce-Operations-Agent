"""View 1: Executive Operations Dashboard."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from frontend.api_client import api_get, api_patch
from frontend.theme import (
    get_palette,
    render_empty_state,
    render_insight_card,
    render_kpi_card,
    render_page_header,
    style_plotly_fig,
)


def render() -> None:
    render_page_header(
        "Executive Overview",
        "Real-time autonomous operations control tower — revenue, risk, fulfillment, sentiment & AI insights.",
    )

    col_f1, col_f2 = st.columns([2, 6])
    with col_f1:
        days = st.selectbox("Reporting Window", options=[7, 14, 30, 60, 90], index=2, format_func=lambda d: f"Last {d} Days")
    with col_f2:
        st.write("")
        if st.button("Refresh Live Metrics", icon="🔄"):
            st.rerun()

    with st.spinner("Loading executive operations telemetry..."):
        data, err = api_get("/api/v1/dashboard/overview", params={"days": days})

    if err:
        st.error(err)
        return
    if not data:
        render_empty_state("No telemetry available", "Seed demo data or ingest real operations records.")
        return

    k = data["kpis"]
    p = get_palette(st.session_state.get("theme_mode", "dark"))

    # KPI Row 1
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card(
            "Total Revenue",
            f"${k['total_revenue']:,.2f}",
            f"vs prior {days}d",
            delta_pct=k["revenue_delta_pct"],
            tone="accent",
        )
    with c2:
        render_kpi_card(
            "Total Orders",
            f"{k['total_orders']:,}",
            f"vs prior {days}d",
            delta_pct=k["orders_delta_pct"],
        )
    with c3:
        render_kpi_card(
            "Avg Order Value",
            f"${k['average_order_value']:,.2f}",
            f"vs prior {days}d",
            delta_pct=k["aov_delta_pct"],
        )
    with c4:
        render_kpi_card(
            "Inventory Valuation",
            f"${k['inventory_cost_value']:,.0f}",
            f"Retail: ${k['inventory_retail_value']:,.0f}",
        )
    with c5:
        render_kpi_card(
            "Stockout Risks",
            str(k["stockout_risk_count"]),
            f"{k['critical_stockout_count']} Critical",
            tone="danger" if k["critical_stockout_count"] > 0 else "success",
        )

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # KPI Row 2
    d1, d2, d3, d4, d5 = st.columns(5)
    with d1:
        render_kpi_card(
            "Replenishment Needed",
            str(k["replenishment_needed_count"]),
            f"Est. ${k['estimated_replenishment_spend']:,.0f}",
            tone="warning" if k["replenishment_needed_count"] > 0 else "success",
        )
    with d2:
        render_kpi_card(
            "Pending POs",
            str(k["pending_purchase_orders"]),
            f"{k['delayed_purchase_orders']} Delayed · {k['pending_approval_pos']} Awaiting Appr.",
            tone="danger" if k["delayed_purchase_orders"] > 0 else None,
        )
    with d3:
        render_kpi_card(
            "Order Exceptions",
            str(k["fulfillment_exceptions"]),
            f"{k['affected_exception_orders']} Orders Affected",
            tone="danger" if k["fulfillment_exceptions"] > 0 else "success",
        )
    with d4:
        render_kpi_card(
            "Customer Sentiment",
            f"{k['avg_review_rating']:.2f} / 5.0",
            f"{k['positive_sentiment_pct']:.1f}% Pos · {k['negative_sentiment_pct']:.1f}% Neg",
            tone="success" if k["positive_sentiment_pct"] >= 60 else "warning",
        )
    with d5:
        render_kpi_card(
            "Open Alerts",
            str(k["open_alerts_count"]),
            "Active Tower Signals",
            tone="danger" if k["open_alerts_count"] > 5 else "warning",
        )

    st.markdown("<div style='height:0.9rem;'></div>", unsafe_allow_html=True)

    # Charts Row 1
    ch1, ch2 = st.columns([1.8, 1])
    with ch1:
        rev_df = pd.DataFrame(data["revenue_trend"])
        if not rev_df.empty:
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=rev_df["date"],
                    y=rev_df["revenue"],
                    mode="lines+markers",
                    name="Revenue ($)",
                    line=dict(color=p["accent"], width=2.6),
                    fill="tozeroy",
                    fillcolor=p["accent_soft"],
                )
            )
            fig.add_trace(
                go.Bar(
                    x=rev_df["date"],
                    y=rev_df["orders"],
                    name="Orders",
                    yaxis="y2",
                    marker_color="rgba(16,185,129,0.35)",
                )
            )
            fig.update_layout(
                yaxis2=dict(title="Orders", overlaying="y", side="right", showgrid=False),
                yaxis_title="Revenue ($)",
            )
            st.plotly_chart(style_plotly_fig(fig, f"Daily Revenue & Order Volume ({days}d)", height=350), width="stretch")
        else:
            render_empty_state("No sales data", "No orders fall within the selected date window.")

    with ch2:
        rb = data["stockout_risk_breakdown"]
        risk_df = pd.DataFrame(
            [{"Risk": k_, "Count": v_} for k_, v_ in rb.items() if v_ > 0]
        )
        if not risk_df.empty:
            color_map = {
                "CRITICAL": "#EF4444",
                "HIGH": "#F97316",
                "MEDIUM": "#F59E0B",
                "HEALTHY": "#10B981",
                "OVERSTOCKED": "#8B5CF6",
            }
            fig_pie = px.pie(
                risk_df,
                names="Risk",
                values="Count",
                hole=0.58,
                color="Risk",
                color_discrete_map=color_map,
            )
            fig_pie.update_traces(textposition="inside", textinfo="value+percent")
            st.plotly_chart(style_plotly_fig(fig_pie, "SKU Stockout Risk Distribution", height=350), width="stretch")

    # Charts Row 2
    ch3, ch4 = st.columns([1.2, 1])
    with ch3:
        cat_df = pd.DataFrame(data["revenue_by_category"])
        if not cat_df.empty:
            fig_cat = px.bar(
                cat_df,
                x="category",
                y="revenue",
                color="revenue",
                color_continuous_scale="Purp" if st.session_state.get("theme_mode") == "dark" else "Blues",
                text_auto=".2s",
            )
            fig_cat.update_layout(coloraxis_showscale=False, xaxis_title="", yaxis_title="Revenue ($)")
            st.plotly_chart(style_plotly_fig(fig_cat, f"Revenue by Category ({days}d)", height=310), width="stretch")

    with ch4:
        sent = data["sentiment_distribution"]
        sent_df = pd.DataFrame(
            [{"Sentiment": s_, "Reviews": c_} for s_, c_ in sent.items() if c_ > 0]
        )
        if not sent_df.empty:
            fig_sent = px.bar(
                sent_df,
                x="Sentiment",
                y="Reviews",
                color="Sentiment",
                color_discrete_map={"POSITIVE": "#10B981", "NEUTRAL": "#94A3B8", "NEGATIVE": "#EF4444"},
                text_auto=True,
            )
            fig_sent.update_layout(showlegend=False, xaxis_title="", yaxis_title="Review Count")
            st.plotly_chart(style_plotly_fig(fig_sent, "Customer Review Sentiment", height=310), width="stretch")

    # AI Operational Insights + Actionable Alerts
    ins_col, alert_col = st.columns([1.15, 1])
    with ins_col:
        st.markdown('<div class="ct-section-title">Grounded AI Operational Insights</div>', unsafe_allow_html=True)
        for ins in data.get("insights", []):
            render_insight_card(ins["title"], ins["detail"], ins["severity"], ins.get("module", ""))
        if not data.get("insights"):
            render_empty_state("All clear", "No critical anomalies detected across operations.")

    with alert_col:
        st.markdown('<div class="ct-section-title">Actionable Control Tower Alerts</div>', unsafe_allow_html=True)
        alerts = data.get("alerts", [])
        if not alerts:
            render_empty_state("Zero open alerts", "All operational alerts are resolved.")
        else:
            for a in alerts[:6]:
                with st.expander(f"[{a['severity']}] {a['title']}", expanded=False):
                    st.write(a["message"])
                    st.caption(f"**Recommended Action:** {a['recommended_action']}")
                    b1, b2 = st.columns(2)
                    with b1:
                        if st.button("Acknowledge", key=f"ack_{a['id']}", width="stretch"):
                            _, aerr = api_patch(f"/api/v1/audit/alerts/{a['id']}", {"status": "ACKNOWLEDGED"})
                            if aerr:
                                st.error(aerr)
                            else:
                                st.success("Alert acknowledged.")
                                st.rerun()
                    with b2:
                        if st.button("Resolve", key=f"res_{a['id']}", width="stretch"):
                            _, rerr = api_patch(f"/api/v1/audit/alerts/{a['id']}", {"status": "RESOLVED"})
                            if rerr:
                                st.error(rerr)
                            else:
                                st.success("Alert resolved.")
                                st.rerun()
