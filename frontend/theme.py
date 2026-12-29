"""Enterprise UI/UX theme, custom CSS, KPI cards, severity chips, and Plotly helpers."""

from __future__ import annotations

import html
import plotly.graph_objects as go
import streamlit as st

PALETTES = {
    "dark": {
        "bg": "#0B1120",
        "surface": "#111827",
        "surface_alt": "#162033",
        "border": "#1F2937",
        "text": "#F1F5F9",
        "muted": "#94A3B8",
        "accent": "#6366F1",
        "accent_soft": "rgba(99, 102, 241, 0.16)",
        "success": "#10B981",
        "warning": "#F59E0B",
        "danger": "#EF4444",
        "info": "#38BDF8",
        "plotly_template": "plotly_dark",
        "grid": "#1E293B",
    },
    "light": {
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_alt": "#F1F5F9",
        "border": "#E2E8F0",
        "text": "#0F172A",
        "muted": "#64748B",
        "accent": "#4F46E5",
        "accent_soft": "rgba(79, 70, 229, 0.10)",
        "success": "#059669",
        "warning": "#D97706",
        "danger": "#DC2626",
        "info": "#0284C7",
        "plotly_template": "plotly_white",
        "grid": "#E2E8F0",
    },
}

SEVERITY_COLORS = {
    "CRITICAL": ("#EF4444", "rgba(239,68,68,0.16)"),
    "HIGH": ("#F97316", "rgba(249,115,22,0.16)"),
    "MEDIUM": ("#F59E0B", "rgba(245,158,11,0.16)"),
    "LOW": ("#38BDF8", "rgba(56,189,248,0.16)"),
    "HEALTHY": ("#10B981", "rgba(16,185,129,0.16)"),
    "GOOD": ("#10B981", "rgba(16,185,129,0.16)"),
    "WATCH": ("#F59E0B", "rgba(245,158,11,0.16)"),
    "AT_RISK": ("#EF4444", "rgba(239,68,68,0.16)"),
    "OVERSTOCKED": ("#8B5CF6", "rgba(139,92,246,0.16)"),
    "DRAFT": ("#38BDF8", "rgba(56,189,248,0.16)"),
    "PENDING": ("#F59E0B", "rgba(245,158,11,0.16)"),
    "PENDING_APPROVAL": ("#F59E0B", "rgba(245,158,11,0.16)"),
    "APPROVED": ("#10B981", "rgba(16,185,129,0.16)"),
    "EXECUTED": ("#10B981", "rgba(16,185,129,0.16)"),
    "RECEIVED": ("#10B981", "rgba(16,185,129,0.16)"),
    "REJECTED": ("#EF4444", "rgba(239,68,68,0.16)"),
    "DELAYED": ("#EF4444", "rgba(239,68,68,0.16)"),
    "IN_TRANSIT": ("#6366F1", "rgba(99,102,241,0.16)"),
    "ORDERED": ("#38BDF8", "rgba(56,189,248,0.16)"),
    "POSITIVE": ("#10B981", "rgba(16,185,129,0.16)"),
    "NEUTRAL": ("#94A3B8", "rgba(148,163,184,0.18)"),
    "NEGATIVE": ("#EF4444", "rgba(239,68,68,0.16)"),
}


def get_palette(mode: str = "dark") -> dict[str, str]:
    return PALETTES["light" if mode == "light" else "dark"]


def inject_theme_css(mode: str = "dark") -> None:
    p = get_palette(mode)
    st.markdown(
        f"""
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

            html, body, [class*="css"] {{
                font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            }}
            .stApp {{
                background-color: {p['bg']};
                color: {p['text']};
            }}
            section[data-testid="stSidebar"] {{
                background-color: {p['surface']};
                border-right: 1px solid {p['border']};
            }}
            section[data-testid="stSidebar"] .stMarkdown,
            section[data-testid="stSidebar"] label {{
                color: {p['text']} !important;
            }}
            .block-container {{
                padding-top: 1.5rem;
                padding-bottom: 2.5rem;
                max-width: 1480px;
            }}
            .ct-page-header {{
                display: flex;
                align-items: center;
                justify-content: space-between;
                flex-wrap: wrap;
                gap: 0.75rem;
                margin-bottom: 1.25rem;
                padding-bottom: 0.85rem;
                border-bottom: 1px solid {p['border']};
            }}
            .ct-page-title {{
                font-size: 1.65rem;
                font-weight: 700;
                letter-spacing: -0.02em;
                color: {p['text']};
                margin: 0;
            }}
            .ct-page-sub {{
                font-size: 0.9rem;
                color: {p['muted']};
                margin-top: 0.2rem;
            }}
            .ct-kpi-card {{
                background: {p['surface']};
                border: 1px solid {p['border']};
                border-radius: 14px;
                padding: 1rem 1.15rem;
                height: 100%;
                transition: transform 0.15s ease, border-color 0.15s ease;
            }}
            .ct-kpi-card:hover {{
                border-color: {p['accent']};
                transform: translateY(-1px);
            }}
            .ct-kpi-label {{
                font-size: 0.76rem;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.05em;
                color: {p['muted']};
                margin-bottom: 0.35rem;
            }}
            .ct-kpi-value {{
                font-size: 1.55rem;
                font-weight: 700;
                color: {p['text']};
                letter-spacing: -0.02em;
                line-height: 1.2;
            }}
            .ct-kpi-meta {{
                font-size: 0.78rem;
                margin-top: 0.35rem;
                color: {p['muted']};
                display: flex;
                align-items: center;
                gap: 0.35rem;
            }}
            .ct-badge {{
                display: inline-flex;
                align-items: center;
                padding: 0.18rem 0.58rem;
                border-radius: 999px;
                font-size: 0.72rem;
                font-weight: 600;
                letter-spacing: 0.03em;
                white-space: nowrap;
            }}
            .ct-insight-card {{
                background: {p['surface']};
                border: 1px solid {p['border']};
                border-left: 4px solid {p['accent']};
                border-radius: 10px;
                padding: 0.85rem 1rem;
                margin-bottom: 0.65rem;
            }}
            .ct-insight-title {{
                font-weight: 600;
                font-size: 0.92rem;
                color: {p['text']};
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
            }}
            .ct-insight-body {{
                font-size: 0.84rem;
                color: {p['muted']};
                margin-top: 0.3rem;
                line-height: 1.45;
            }}
            .ct-section-title {{
                font-size: 1.05rem;
                font-weight: 600;
                color: {p['text']};
                margin: 0.9rem 0 0.5rem 0;
            }}
            .ct-demo-banner {{
                background: rgba(245, 158, 11, 0.12);
                border: 1px solid rgba(245, 158, 11, 0.35);
                color: {p['warning']};
                border-radius: 8px;
                padding: 0.42rem 0.75rem;
                font-size: 0.78rem;
                font-weight: 600;
            }}
            .ct-empty {{
                background: {p['surface']};
                border: 1px dashed {p['border']};
                border-radius: 12px;
                padding: 2rem;
                text-align: center;
                color: {p['muted']};
            }}
            .ct-agent-pill {{
                background: {p['accent_soft']};
                color: {p['accent']};
                border-radius: 8px;
                padding: 0.2rem 0.55rem;
                font-size: 0.74rem;
                font-weight: 600;
                display: inline-block;
                margin: 0.15rem 0.2rem 0.15rem 0;
            }}
            div[data-testid="stMetric"] {{
                background: {p['surface']};
                border: 1px solid {p['border']};
                border-radius: 12px;
                padding: 0.85rem 1rem;
            }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str, *, show_demo_badge: bool = True) -> None:
    badge = (
        '<div class="ct-demo-banner">● DEMO DATASET ACTIVE</div>' if show_demo_badge else ""
    )
    st.markdown(
        f"""
        <div class="ct-page-header">
            <div>
                <h1 class="ct-page-title">{html.escape(title)}</h1>
                <div class="ct-page-sub">{html.escape(subtitle)}</div>
            </div>
            {badge}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str,
    meta: str = "",
    *,
    delta_pct: float | None = None,
    invert_delta: bool = False,
    tone: str | None = None,
) -> None:
    p = get_palette(st.session_state.get("theme_mode", "dark"))
    val_color = p["text"]
    if tone == "danger":
        val_color = p["danger"]
    elif tone == "warning":
        val_color = p["warning"]
    elif tone == "success":
        val_color = p["success"]
    elif tone == "accent":
        val_color = p["accent"]

    delta_html = ""
    if delta_pct is not None:
        good = (delta_pct <= 0) if invert_delta else (delta_pct >= 0)
        d_col = p["success"] if good else p["danger"]
        arrow = "▲" if delta_pct >= 0 else "▼"
        delta_html = f'<span style="color:{d_col};font-weight:600;">{arrow} {abs(delta_pct):.1f}%</span>'

    meta_text = f"<span>{html.escape(meta)}</span>" if meta else ""
    st.markdown(
        f"""
        <div class="ct-kpi-card">
            <div class="ct-kpi-label">{html.escape(label)}</div>
            <div class="ct-kpi-value" style="color:{val_color};">{html.escape(value)}</div>
            <div class="ct-kpi-meta">{delta_html}{meta_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def severity_badge_html(label: str) -> str:
    key = (label or "NEUTRAL").upper()
    fg, bg = SEVERITY_COLORS.get(key, ("#94A3B8", "rgba(148,163,184,0.18)"))
    return f'<span class="ct-badge" style="color:{fg};background:{bg};">{html.escape(key.replace("_", " "))}</span>'


def render_insight_card(title: str, detail: str, severity: str, module: str = "") -> None:
    fg, _ = SEVERITY_COLORS.get(severity.upper(), ("#6366F1", ""))
    mod_html = f'<div style="font-size:0.74rem;color:{fg};margin-top:0.35rem;font-weight:600;">→ {html.escape(module)}</div>' if module else ""
    st.markdown(
        f"""
        <div class="ct-insight-card" style="border-left-color:{fg};">
            <div class="ct-insight-title">
                <span>{html.escape(title)}</span>
                {severity_badge_html(severity)}
            </div>
            <div class="ct-insight-body">{html.escape(detail)}</div>
            {mod_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(title: str, message: str) -> None:
    st.markdown(
        f"""
        <div class="ct-empty">
            <div style="font-weight:600;font-size:1rem;margin-bottom:0.35rem;">{html.escape(title)}</div>
            <div style="font-size:0.86rem;">{html.escape(message)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def style_plotly_fig(fig: go.Figure, title: str | None = None, height: int = 340) -> go.Figure:
    p = get_palette(st.session_state.get("theme_mode", "dark"))
    fig.update_layout(
        template=p["plotly_template"],
        title=title,
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color=p["text"], size=12),
        margin=dict(l=16, r=16, t=42 if title else 18, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(gridcolor=p["grid"], zerolinecolor=p["grid"]),
        yaxis=dict(gridcolor=p["grid"], zerolinecolor=p["grid"]),
    )
    return fig
