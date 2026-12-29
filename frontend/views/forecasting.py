"""View 3: Advanced Demand Forecasting."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from frontend.api_client import api_get
from frontend.theme import get_palette, render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Demand Forecasting",
        "Statistical model comparison: SMA, WMA, Single Exponential Smoothing, and Holt's Linear Trend with 95% confidence intervals.",
    )

    p = get_palette(st.session_state.get("theme_mode", "dark"))
    inv_data, err = api_get("/api/v1/inventory")
    if err:
        st.error(err)
        return
    products = inv_data.get("items", []) if inv_data else []
    if not products:
        render_empty_state("No products", "Seed demo data to generate demand forecasts.")
        return

    c1, c2 = st.columns([2.2, 1])
    with c1:
        selected = st.selectbox(
            "Select SKU to Forecast",
            options=products,
            format_func=lambda x: f"{x['sku']} — {x['name']} ({x['category']})",
        )
    with c2:
        horizon = st.radio("Forecast Horizon", options=[7, 14, 30], index=2, horizontal=True, format_func=lambda h: f"{h} Days")

    tab_sku, tab_port = st.tabs(["SKU Deep-Dive & Model Comparison", "Portfolio Forecast Summary"])

    with tab_sku:
        with st.spinner("Fitting SMA, WMA, SES & Holt's Linear Trend models..."):
            fc, ferr = api_get(f"/api/v1/forecasting/products/{selected['product_id']}", params={"horizon": horizon})
        if ferr:
            st.error(ferr)
            return

        if fc.get("cold_start"):
            st.warning(f"**Cold-Start Fallback Active:** {fc.get('cold_start_reason')}")

        best_row = fc["model_comparison"][0]
        k1, k2, k3, k4, k5 = st.columns(5)
        with k1:
            render_kpi_card("Winning Model", fc["best_model"], fc["best_model_label"], tone="accent")
        with k2:
            render_kpi_card("7-Day Forecast", f"{fc['horizons_summary']['7']:.1f} units", f"Avg {fc['avg_daily_forecast']:.2f}/day")
        with k3:
            render_kpi_card("14-Day Forecast", f"{fc['horizons_summary']['14']:.1f} units", f"Trend: {fc['trend_direction']}")
        with k4:
            render_kpi_card("30-Day Forecast", f"{fc['horizons_summary']['30']:.1f} units", f"Delta: {fc['trend_pct']:+.1f}%")
        with k5:
            mape_txt = f"{best_row['mape']:.1f}%" if best_row["mape"] is not None else "N/A"
            rmse_txt = f"{best_row['rmse']:.2f}" if best_row["rmse"] is not None else "N/A"
            render_kpi_card("Best RMSE / MAPE", rmse_txt, f"MAPE: {mape_txt} (zero-safe)")

        # Historical vs Predicted Chart
        hist_df = pd.DataFrame(fc["history"])
        sel_df = pd.DataFrame(fc["selected_forecast"])

        fig = go.Figure()
        if not hist_df.empty:
            fig.add_trace(
                go.Scatter(
                    x=hist_df["date"],
                    y=hist_df["demand"],
                    mode="lines",
                    name="Historical Demand",
                    line=dict(color=p["muted"], width=1.8),
                )
            )
        if not sel_df.empty:
            # 95% confidence band
            fig.add_trace(
                go.Scatter(
                    x=pd.concat([sel_df["date"], sel_df["date"][::-1]]),
                    y=pd.concat([sel_df["upper_95"], sel_df["lower_95"][::-1]]),
                    fill="toself",
                    fillcolor=p["accent_soft"],
                    line=dict(color="rgba(0,0,0,0)"),
                    hoverinfo="skip",
                    name="95% Confidence Interval",
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=sel_df["date"],
                    y=sel_df["predicted"],
                    mode="lines+markers",
                    name=f"Best Forecast ({fc['best_model']})",
                    line=dict(color=p["accent"], width=2.8),
                )
            )

        # Optional overlay of competing models
        model_colors = {"SMA": "#10B981", "WMA": "#F59E0B", "SES": "#38BDF8", "HOLT": "#EC4899"}
        for m_name, pts in fc.get("forecasts_by_model", {}).items():
            if m_name in {fc["best_model"], "COLD_START_BASELINE"}:
                continue
            mdf = pd.DataFrame(pts)
            fig.add_trace(
                go.Scatter(
                    x=mdf["date"],
                    y=mdf["predicted"],
                    mode="lines",
                    name=m_name,
                    line=dict(color=model_colors.get(m_name, "#94A3B8"), width=1.4, dash="dot"),
                )
            )

        fig.update_layout(xaxis_title="Date", yaxis_title="Daily Units")
        st.plotly_chart(style_plotly_fig(fig, f"{fc['sku']} — Historical vs {horizon}-Day Forecast Comparison", height=390), width="stretch")

        st.markdown('<div class="ct-section-title">Model Accuracy Comparison (Holdout Backtest)</div>', unsafe_allow_html=True)
        comp_df = pd.DataFrame(fc["model_comparison"])
        st.dataframe(
            comp_df[
                [
                    "model", "label", "is_best", "mae", "rmse", "mape",
                    "smape", "mape_valid_points", "zero_points_excluded",
                    "forecast_daily_avg", "forecast_total",
                ]
            ].rename(
                columns={
                    "model": "Model", "label": "Algorithm", "is_best": "Selected",
                    "mae": "MAE", "rmse": "RMSE", "mape": "MAPE (%)",
                    "smape": "sMAPE (%)", "mape_valid_points": "Non-Zero Pts",
                    "zero_points_excluded": "Zero Pts Skipped",
                    "forecast_daily_avg": "Avg/Day", "forecast_total": f"{horizon}d Total",
                }
            ),
            width="stretch",
            hide_index=True,
        )

    with tab_port:
        with st.spinner("Computing portfolio forecast across all active SKUs..."):
            port, perr = api_get("/api/v1/forecasting/portfolio", params={"horizon": horizon})
        if perr:
            st.error(perr)
            return
        k1, k2, k3 = st.columns(3)
        with k1:
            render_kpi_card("SKUs Forecasted", str(port["total_skus"]), f"{horizon}-day horizon")
        with k2:
            render_kpi_card("Increasing Trend SKUs", str(port["increasing_demand_skus"]), "Growing ≥12% vs prior 14d", tone="accent")
        with k3:
            render_kpi_card("Cold-Start SKUs", str(port["cold_start_skus"]), "Category peer fallback active", tone="warning" if port["cold_start_skus"] else "success")

        st.dataframe(pd.DataFrame(port["products"]), width="stretch", hide_index=True)
