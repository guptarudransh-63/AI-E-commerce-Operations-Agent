"""View 8: Multi-Agent AI Operations Assistant."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import api_get, api_post
from frontend.theme import render_page_header

SUGGESTED_PROMPTS = [
    "Which products are at risk of stockout?",
    "What should I reorder today?",
    "Which suppliers have the worst delivery performance?",
    "Which orders are delayed?",
    "What products have the most negative reviews?",
    "Forecast demand for the next 30 days.",
    "Generate a supplier replenishment email.",
]


def render() -> None:
    render_page_header(
        "AI Operations Assistant",
        "Multi-agent orchestrator coordinating 6 specialized operational agents with grounded tool execution & deterministic offline fallback.",
    )

    agents_meta, _ = api_get("/api/v1/assistant/agents")

    c_main, c_side = st.columns([2.35, 1])

    with c_side:
        st.markdown("#### Agent Roster")
        if agents_meta:
            orch = agents_meta["orchestrator"]
            mode_badge = "OpenAI Tool-Calling" if orch["mode"] == "openai_tool_calling" else "Offline Deterministic"
            st.success(f"**Orchestrator Mode:** {mode_badge}")
            for sp in agents_meta["specialists"]:
                with st.expander(sp["name"], expanded=False):
                    st.caption(sp["description"])
                    st.caption(f"Tools: `{', '.join(sp['owned_tools'])}`")
            st.markdown("#### Safety Policy")
            for rule in agents_meta["safety_policy"]:
                st.caption(f"• {rule}")

        force_offline = st.toggle("Force Deterministic Offline Mode", value=False)
        if st.button("Clear Conversation", width="stretch"):
            st.session_state["assistant_history"] = []
            st.rerun()

    with c_main:
        if "assistant_history" not in st.session_state:
            st.session_state["assistant_history"] = []

        st.markdown("**Quick Operational Queries:**")
        q_cols = st.columns(2)
        pending_prompt = None
        for idx, qp in enumerate(SUGGESTED_PROMPTS):
            with q_cols[idx % 2]:
                if st.button(qp, key=f"qp_{idx}", width="stretch"):
                    pending_prompt = qp

        for msg in st.session_state["assistant_history"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("agents_invoked"):
                    pills = " ".join(f'<span class="ct-agent-pill">{a}</span>' for a in msg["agents_invoked"])
                    st.markdown(pills, unsafe_allow_html=True)
                if msg.get("tool_calls"):
                    with st.expander(f"Tool Audit Trace ({len(msg['tool_calls'])} calls)", expanded=False):
                        st.json(msg["tool_calls"])
                if msg.get("safety_notice"):
                    st.caption(msg["safety_notice"])

        user_input = st.chat_input("Ask about stockouts, forecasts, POs, delayed orders, reviews, suppliers, or draft an email...")
        active_prompt = pending_prompt or user_input

        if active_prompt:
            st.session_state["assistant_history"].append({"role": "user", "content": active_prompt})
            with st.chat_message("user"):
                st.markdown(active_prompt)

            with st.chat_message("assistant"):
                with st.spinner("Orchestrating specialized operational agents..."):
                    history_payload = [
                        {"role": m["role"], "content": m["content"]}
                        for m in st.session_state["assistant_history"][:-1]
                    ]
                    res, err = api_post(
                        "/api/v1/assistant/chat",
                        {
                            "message": active_prompt,
                            "history": history_payload,
                            "force_offline": force_offline,
                        },
                    )
                if err:
                    st.error(err)
                elif res:
                    st.markdown(res["response"])
                    pills = " ".join(f'<span class="ct-agent-pill">{a}</span>' for a in res.get("agents_invoked", []))
                    st.markdown(pills, unsafe_allow_html=True)
                    with st.expander(f"Tool Audit Trace ({len(res.get('tool_calls', []))} calls)", expanded=False):
                        st.json(res.get("tool_calls", []))
                    st.caption(res.get("safety_notice", ""))
                    st.session_state["assistant_history"].append(
                        {
                            "role": "assistant",
                            "content": res["response"],
                            "agents_invoked": res.get("agents_invoked", []),
                            "tool_calls": res.get("tool_calls", []),
                            "safety_notice": res.get("safety_notice", ""),
                        }
                    )
