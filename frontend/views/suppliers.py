"""View 7: Supplier Management & AI Supplier Communication Drafts."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.api_client import api_get, api_patch, api_post
from frontend.theme import render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Supplier Management",
        "Supplier reliability scoring, lead-time variance tracking, delayed PO monitoring & DRAFT-only AI email communication.",
    )

    data, err = api_get("/api/v1/suppliers")
    if err:
        st.error(err)
        return
    sups = data["suppliers"]
    s = data["summary"]

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card("Total Suppliers", str(s["total_suppliers"]), f"{s['good_count']} Good · {s['watch_count']} Watch")
    with c2:
        render_kpi_card("At-Risk Vendors", str(s["at_risk_count"]), "Reliability < 70", tone="danger" if s["at_risk_count"] else "success")
    with c3:
        render_kpi_card("Avg Reliability", f"{s['avg_reliability_score']:.1f}/100", "Weighted SLA score", tone="accent")
    with c4:
        render_kpi_card("Delayed POs", str(s["total_delayed_pos"]), "Past expected date", tone="danger" if s["total_delayed_pos"] else "success")
    with c5:
        drafts_data, _ = api_get("/api/v1/emails", params={"status": "DRAFT"})
        draft_cnt = len(drafts_data.get("drafts", [])) if drafts_data else 0
        render_kpi_card("Pending Email Drafts", str(draft_cnt), "Requires approval", tone="warning" if draft_cnt else "success")

    tab1, tab2, tab3 = st.tabs(["Supplier Performance & Comparison", "Purchase Order History", "AI Supplier Email Drafts"])

    with tab1:
        if not sups:
            render_empty_state("No suppliers", "Add or seed suppliers to monitor performance.")
        else:
            df = pd.DataFrame(sups)
            ch1, ch2 = st.columns(2)
            with ch1:
                fig_rel = px.bar(
                    df,
                    x="name",
                    y="reliability_score",
                    color="risk_tier",
                    color_discrete_map={"GOOD": "#10B981", "WATCH": "#F59E0B", "AT_RISK": "#EF4444"},
                    text_auto=".1f",
                )
                fig_rel.update_layout(xaxis_title="", yaxis_title="Reliability Score (0-100)", yaxis_range=[0, 105])
                st.plotly_chart(style_plotly_fig(fig_rel, "Supplier Reliability Score Comparison", height=320), width="stretch")
            with ch2:
                fig_lt = px.bar(
                    df,
                    x="code",
                    y=["quoted_lead_time_days", "avg_actual_lead_time_days"],
                    barmode="group",
                    labels={"value": "Days", "variable": "Metric"},
                    color_discrete_map={"quoted_lead_time_days": "#38BDF8", "avg_actual_lead_time_days": "#EF4444"},
                )
                st.plotly_chart(style_plotly_fig(fig_lt, "Quoted vs Actual Lead Time (Days)", height=320), width="stretch")

            st.dataframe(
                df[[
                    "code", "name", "country", "category_focus", "risk_tier",
                    "reliability_score", "on_time_delivery_pct", "quoted_lead_time_days",
                    "avg_actual_lead_time_days", "lead_time_variance_days",
                    "delayed_pos", "open_pos", "negative_review_pct", "low_stock_skus",
                    "total_po_spend",
                ]],
                width="stretch",
                hide_index=True,
            )

    with tab2:
        po_data, _ = api_get("/api/v1/replenishment/purchase-orders")
        pos = po_data.get("purchase_orders", []) if po_data else []
        if pos:
            st.dataframe(
                pd.DataFrame(pos)[[
                    "po_number", "supplier_name", "status", "is_overdue",
                    "days_overdue", "order_date", "expected_date", "received_date",
                    "total_amount", "notes",
                ]],
                width="stretch",
                hide_index=True,
            )
        else:
            render_empty_state("No PO history", "Purchase orders will appear here.")

    with tab3:
        st.info(
            "**Communication Guardrail:** All AI-generated supplier emails are saved strictly as **DRAFT**. "
            "No email is ever sent autonomously without explicit **manager/admin** approval."
        )
        with st.expander("Generate New AI Supplier Email Draft", expanded=True):
            with st.form("email_gen_form"):
                g1, g2, g3 = st.columns([2, 1.5, 1.5])
                with g1:
                    sel_sup = st.selectbox("Supplier", sups, format_func=lambda x: f"{x['code']} — {x['name']} ({x['risk_tier']})")
                with g2:
                    purpose = st.selectbox(
                        "Email Purpose",
                        ["replenishment", "delayed_po", "quality_complaint", "delivery_inquiry"],
                        format_func=lambda x: x.replace("_", " ").title(),
                    )
                with g3:
                    sku_opt = st.text_input("Optional SKU / PO#", placeholder="e.g. AU-2001")
                ctx = st.text_input("Additional Context Note", placeholder="Optional operator instructions...")
                gen_btn = st.form_submit_button("Generate DRAFT Email", type="primary")
                if gen_btn:
                    body = {"supplier_id": sel_sup["supplier_id"], "purpose": purpose, "context_note": ctx or None}
                    if sku_opt.strip().upper().startswith("PO-"):
                        body["po_number"] = sku_opt.strip().upper()
                    elif sku_opt.strip():
                        body["sku"] = sku_opt.strip().upper()
                    res, gerr = api_post("/api/v1/emails/generate", body)
                    if gerr:
                        st.error(gerr)
                    else:
                        st.success(f"Draft #{res['id']} created in DRAFT status (not sent).")
                        st.rerun()

        all_drafts_data, derr = api_get("/api/v1/emails")
        if derr:
            st.error(derr)
            return
        drafts = all_drafts_data.get("drafts", []) if all_drafts_data else []
        if not drafts:
            render_empty_state("No email drafts", "Generate a supplier email draft above or via the AI Operations Assistant.")
        else:
            for d in drafts:
                with st.expander(f"[{d['status']}] #{d['id']} — {d['subject']} ({d['supplier_name']})", expanded=(d["status"] == "DRAFT")):
                    st.caption(f"To: `{d['recipient_email']}` · Purpose: `{d['purpose']}` · Generated by: `{d['generated_by']}`")
                    if d["status"] == "DRAFT":
                        subj = st.text_input("Subject", value=d["subject"], key=f"em_subj_{d['id']}")
                        body_txt = st.text_area("Body", value=d["body"], height=200, key=f"em_body_{d['id']}")
                        note = st.text_input("Approval Note", key=f"em_note_{d['id']}", placeholder="Optional manager note")
                        eb1, eb2, eb3 = st.columns(3)
                        with eb1:
                            if st.button("Save Edits", key=f"em_save_{d['id']}", width="stretch"):
                                _, uerr = api_patch(f"/api/v1/emails/{d['id']}", {"subject": subj, "body": body_txt})
                                if uerr:
                                    st.error(uerr)
                                else:
                                    st.success("Draft updated.")
                                    st.rerun()
                        with eb2:
                            if st.button("Approve Draft (Manager)", key=f"em_app_{d['id']}", type="primary", width="stretch"):
                                _, aerr = api_post(f"/api/v1/emails/{d['id']}/decide", {"decision": "APPROVE", "note": note})
                                if aerr:
                                    st.error(aerr)
                                else:
                                    st.success("Email approved and queued (simulated, not sent externally).")
                                    st.rerun()
                        with eb3:
                            if st.button("Reject Draft", key=f"em_rej_{d['id']}", width="stretch"):
                                _, rerr = api_post(f"/api/v1/emails/{d['id']}/decide", {"decision": "REJECT", "note": note})
                                if rerr:
                                    st.error(rerr)
                                else:
                                    st.info("Draft rejected.")
                                    st.rerun()
                    else:
                        st.code(d["body"], language="text")
                        st.caption(f"Decision by `{d.get('approved_by')}` at `{d.get('approved_at')}` · Note: {d.get('approval_note') or '—'}")
