"""View 4: AI Replenishment Planning & Human-in-the-Loop PO Approvals."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.api_client import api_get, api_patch, api_post
from frontend.theme import render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Replenishment Planning",
        "ROP = Avg Daily Demand × Lead Time + Safety Stock  |  Net Order Qty = max(0, Target − Available − Incoming PO), adjusted for MOQ & pack multiple.",
    )
    st.info(
        "**Human-in-the-Loop Safety:** Purchase orders are NEVER placed automatically. "
        "Approving a recommendation requires **manager** or **admin** role and logs an immutable audit trail."
    )

    tab1, tab2, tab3 = st.tabs(["Live Replenishment Plan", "Pending Approval Queue", "Purchase Order Tracker"])

    with tab1:
        b1, b2 = st.columns([2, 6])
        with b1:
            if st.button("Sync Recommendations to Queue", type="primary", width="stretch"):
                res, serr = api_post("/api/v1/replenishment/recommendations/sync")
                if serr:
                    st.error(serr)
                else:
                    st.success(f"Synced {res['count']} recommendation(s) to approval queue (no POs placed).")
                    st.rerun()

        only_act = st.checkbox("Show only actionable SKUs (Recommended Order Qty > 0)", value=True)
        with st.spinner("Computing deterministic replenishment plan..."):
            plan, err = api_get("/api/v1/replenishment/plan", params={"only_actionable": only_act})
        if err:
            st.error(err)
            return

        s = plan["summary"]
        recs = plan["recommendations"]
        c1, c2, c3, c4, c5 = st.columns(5)
        with c1:
            render_kpi_card("Actionable SKUs", str(s["actionable_count"]), f"of {s['total_evaluated']} evaluated")
        with c2:
            render_kpi_card("CRITICAL", str(s["critical_count"]), "Order immediately", tone="danger" if s["critical_count"] else "success")
        with c3:
            render_kpi_card("HIGH", str(s["high_count"]), "At or below ROP", tone="warning" if s["high_count"] else "success")
        with c4:
            render_kpi_card("MEDIUM", str(s["medium_count"]), "Approaching buffer")
        with c5:
            render_kpi_card("Est. Order Spend", f"${s['estimated_total_spend']:,.2f}", "Prioritized PO budget", tone="accent")

        if recs:
            df = pd.DataFrame(recs)
            top_spend = df[df["recommended_order_qty"] > 0].head(12)
            if not top_spend.empty:
                fig = px.bar(
                    top_spend,
                    x="sku",
                    y="estimated_cost",
                    color="priority",
                    hover_data=["recommended_order_qty", "supplier_name", "days_until_stockout"],
                    color_discrete_map={"CRITICAL": "#EF4444", "HIGH": "#F97316", "MEDIUM": "#F59E0B", "LOW": "#38BDF8"},
                )
                fig.update_layout(xaxis_title="", yaxis_title="Estimated PO Cost ($)")
                st.plotly_chart(style_plotly_fig(fig, "Estimated Replenishment Spend by Priority SKU", height=320), width="stretch")

            cols = [
                "priority", "sku", "product_name", "supplier_name", "available_stock",
                "incoming_po_stock", "reorder_point", "safety_stock", "target_stock",
                "recommended_order_qty", "min_order_qty", "pack_multiple",
                "estimated_cost", "days_until_stockout", "demand_trend", "rationale",
            ]
            st.dataframe(df[cols], width="stretch", hide_index=True)
        else:
            render_empty_state("Healthy inventory", "No SKUs currently require replenishment.")

    with tab2:
        qdata, qerr = api_get("/api/v1/replenishment/recommendations")
        if qerr:
            st.error(qerr)
            return
        saved = qdata.get("recommendations", []) if qdata else []
        if not saved:
            render_empty_state("Queue empty", "Click 'Sync Recommendations to Queue' in the first tab to populate reviewable items.")
        else:
            pending = [r for r in saved if r["status"] == "PENDING"]
            decided = [r for r in saved if r["status"] != "PENDING"]
            st.markdown(f"**{len(pending)} Pending Approval** · {len(decided)} Previously Decided")
            for r in pending:
                with st.expander(f"[{r['priority']}] {r['title']} — ${r['estimated_cost']:,.2f}", expanded=(r["priority"] == "CRITICAL")):
                    st.write(f"**Supplier:** {r.get('supplier_name') or r.get('supplier_id')}  |  **Rationale:** {r['rationale']}")
                    meta = r.get("metadata", {})
                    st.caption(
                        f"Available: {meta.get('available_stock')} · Incoming PO: {meta.get('incoming_po_stock')} · "
                        f"ROP: {meta.get('reorder_point')} · Target: {meta.get('target_stock')} · "
                        f"MOQ: {meta.get('min_order_qty')} · Pack Multiple: {meta.get('pack_multiple')}"
                    )
                    o1, o2, o3, o4 = st.columns([1.2, 2.2, 1, 1])
                    with o1:
                        ov_qty = st.number_input(
                            "Order Qty",
                            min_value=1,
                            value=int(r["recommended_quantity"] or 10),
                            key=f"rec_qty_{r['id']}",
                        )
                    with o2:
                        note = st.text_input("Approval / Rejection Note", key=f"rec_note_{r['id']}", placeholder="Optional operator note")
                    with o3:
                        st.write("")
                        if st.button("Approve → PO", key=f"rec_app_{r['id']}", type="primary", width="stretch"):
                            res, derr = api_post(
                                f"/api/v1/replenishment/recommendations/{r['id']}/decide",
                                {"decision": "APPROVE", "override_quantity": int(ov_qty), "note": note},
                            )
                            if derr:
                                st.error(derr)
                            else:
                                st.success(f"Approved! Created PO `{res['linked_po_number']}`.")
                                st.rerun()
                    with o4:
                        st.write("")
                        if st.button("Reject", key=f"rec_rej_{r['id']}", width="stretch"):
                            _, derr = api_post(
                                f"/api/v1/replenishment/recommendations/{r['id']}/decide",
                                {"decision": "REJECT", "note": note},
                            )
                            if derr:
                                st.error(derr)
                            else:
                                st.info("Recommendation rejected.")
                                st.rerun()

            if decided:
                st.markdown('<div class="ct-section-title">Decision History</div>', unsafe_allow_html=True)
                st.dataframe(
                    pd.DataFrame(decided)[["id", "priority", "sku", "status", "recommended_quantity", "estimated_cost", "reviewed_by", "linked_po_id", "review_note"]],
                    width="stretch",
                    hide_index=True,
                )

    with tab3:
        po_data, po_err = api_get("/api/v1/replenishment/purchase-orders")
        if po_err:
            st.error(po_err)
            return
        pos = po_data.get("purchase_orders", []) if po_data else []
        if not pos:
            render_empty_state("No purchase orders", "Approved recommendations will create POs here.")
        else:
            podf = pd.DataFrame(pos)
            st.dataframe(
                podf[["po_number", "supplier_name", "status", "is_overdue", "days_overdue", "order_date", "expected_date", "received_date", "total_amount", "approved_by", "is_demo"]],
                width="stretch",
                hide_index=True,
            )
            open_pos = [p_ for p_ in pos if p_["status"] not in {"RECEIVED", "CANCELLED"}]
            if open_pos:
                st.markdown('<div class="ct-section-title">Advance Purchase Order Status (Manager/Admin)</div>', unsafe_allow_html=True)
                p_col1, p_col2, p_col3, p_col4 = st.columns([2, 1.5, 2, 1])
                with p_col1:
                    chosen_po = st.selectbox("PO Number", open_pos, format_func=lambda x: f"{x['po_number']} ({x['status']}) — {x['supplier_name']}")
                with p_col2:
                    new_st = st.selectbox("Target Status", ["APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED", "RECEIVED", "CANCELLED"])
                with p_col3:
                    st_note = st.text_input("Status Note", placeholder="e.g. Received at Warehouse Dock A")
                with p_col4:
                    st.write("")
                    if st.button("Update Status", type="primary", width="stretch"):
                        _, uerr = api_patch(
                            f"/api/v1/replenishment/purchase-orders/{chosen_po['id']}/status",
                            {"status": new_st, "note": st_note},
                        )
                        if uerr:
                            st.error(uerr)
                        else:
                            st.success(f"Updated {chosen_po['po_number']} → {new_st}.")
                            st.rerun()
