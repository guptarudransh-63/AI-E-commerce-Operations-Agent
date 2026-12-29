"""View 6: Customer Review Intelligence."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from frontend.api_client import api_get, api_post
from frontend.theme import render_empty_state, render_kpi_card, render_page_header, style_plotly_fig


def render() -> None:
    render_page_header(
        "Customer Reviews",
        "NLP sentiment scoring & recurring complaint detection: packaging damage, battery issues, durability, delivery delays & sizing.",
    )

    days = st.selectbox("Analysis Window", [30, 60, 90, 180], index=2, format_func=lambda d: f"Last {d} Days")
    data, err = api_get("/api/v1/reviews/summary", params={"days": days})
    if err:
        st.error(err)
        return
    if not data or data["total_reviews"] == 0:
        render_empty_state("No reviews found", "Customer feedback will appear here once ingested.")
        return

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_kpi_card("Total Reviews", str(data["total_reviews"]), f"Window: {days}d")
    with c2:
        render_kpi_card("Avg Rating", f"{data['avg_rating']:.2f} / 5", f"Polarity {data['avg_sentiment_score']:+.2f}")
    with c3:
        render_kpi_card("Positive", f"{data['positive_pct']:.1f}%", f"{data['sentiment_distribution']['POSITIVE']} reviews", tone="success")
    with c4:
        render_kpi_card("Neutral", f"{data['neutral_pct']:.1f}%", f"{data['sentiment_distribution']['NEUTRAL']} reviews")
    with c5:
        render_kpi_card("Negative", f"{data['negative_pct']:.1f}%", f"{data['sentiment_distribution']['NEGATIVE']} reviews", tone="danger" if data["negative_pct"] > 20 else "warning")

    tab1, tab2, tab3 = st.tabs(["Sentiment & Complaint Topics", "Product-Level Feedback", "Live NLP Analyzer"])

    with tab1:
        ch1, ch2 = st.columns([1.2, 1])
        with ch1:
            t_df = pd.DataFrame(data["topic_counts"])
            if not t_df.empty:
                fig_t = px.bar(
                    t_df,
                    x="label",
                    y="count",
                    color="count",
                    color_continuous_scale="Reds",
                    text_auto=True,
                )
                fig_t.update_layout(coloraxis_showscale=False, xaxis_title="", yaxis_title="Mentions")
                st.plotly_chart(style_plotly_fig(fig_t, "Recurring Complaint Topic Breakdown", height=320), width="stretch")
        with ch2:
            tr_df = pd.DataFrame(data["trend"])
            if not tr_df.empty:
                fig_tr = px.bar(
                    tr_df,
                    x="week",
                    y=["positive", "neutral", "negative"],
                    barmode="stack",
                    color_discrete_map={"positive": "#10B981", "neutral": "#94A3B8", "negative": "#EF4444"},
                )
                fig_tr.update_layout(xaxis_title="Week", yaxis_title="Reviews")
                st.plotly_chart(style_plotly_fig(fig_tr, "Weekly Sentiment Trend", height=320), width="stretch")

        st.markdown('<div class="ct-section-title">Topic Remediation Guidance</div>', unsafe_allow_html=True)
        st.dataframe(
            t_df[["label", "count", "share_pct", "recommended_action"]].rename(
                columns={"label": "Complaint Topic", "count": "Mentions", "share_pct": "Share (%)", "recommended_action": "Recommended Action"}
            ),
            width="stretch",
            hide_index=True,
        )

        if data.get("top_negative_phrases"):
            st.markdown('<div class="ct-section-title">Top Negative TF-IDF Phrases</div>', unsafe_allow_html=True)
            st.dataframe(pd.DataFrame(data["top_negative_phrases"]), width="stretch", hide_index=True)

    with tab2:
        pats = pd.DataFrame(data["product_complaint_patterns"])
        if not pats.empty:
            st.dataframe(
                pats[[
                    "sku", "product_name", "category", "supplier_name",
                    "review_count", "negative_count", "negative_rate_pct",
                    "avg_rating", "avg_sentiment", "top_topics",
                ]],
                width="stretch",
                hide_index=True,
            )

        st.markdown('<div class="ct-section-title">Browse Raw Reviews</div>', unsafe_allow_html=True)
        rf1, rf2 = st.columns(2)
        with rf1:
            sent_f = st.selectbox("Sentiment", ["All", "NEGATIVE", "NEUTRAL", "POSITIVE"])
        with rf2:
            top_f = st.selectbox(
                "Complaint Topic",
                ["All", "packaging_damage", "battery_issues", "product_durability", "delivery_delays", "sizing_fitting"],
            )
        rparams = {"limit": 100}
        if sent_f != "All":
            rparams["sentiment"] = sent_f
        if top_f != "All":
            rparams["topic"] = top_f
        rdata, _ = api_get("/api/v1/reviews", params=rparams)
        if rdata and rdata.get("reviews"):
            st.dataframe(
                pd.DataFrame(rdata["reviews"])[[
                    "review_date", "sku", "product_name", "rating",
                    "sentiment_label", "sentiment_score", "topic_labels",
                    "title", "review_text",
                ]],
                width="stretch",
                hide_index=True,
            )

    with tab3:
        st.caption("Test the deterministic NLP sentiment & complaint classifier on any review text.")
        txt = st.text_area(
            "Sample Review Text",
            value="The box arrived crushed and poorly packed, and the battery drains way too fast after one day.",
            height=110,
        )
        rating = st.slider("Optional Star Rating", min_value=1, max_value=5, value=2)
        if st.button("Analyze Review Text", type="primary"):
            res, aerr = api_post("/api/v1/reviews/analyze", {"text": txt, "rating": rating})
            if aerr:
                st.error(aerr)
            else:
                col1, col2, col3 = st.columns(3)
                col1.metric("Sentiment", res["sentiment_label"])
                col2.metric("Polarity Score", f"{res['sentiment_score']:+.3f}")
                col3.metric("Detected Topics", ", ".join(res["topic_labels"]) or "None")
