"""Tests for supplier reliability scoring and delayed vendor identification."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.services.supplier_service import compute_reliability_score, get_supplier_performance


def test_reliability_score_bounds():
    best = compute_reliability_score(
        on_time_rate_pct=100.0,
        avg_lead_time_variance_days=0.0,
        quality_negative_rate_pct=0.0,
        delayed_po_count=0,
    )
    worst = compute_reliability_score(
        on_time_rate_pct=10.0,
        avg_lead_time_variance_days=10.0,
        quality_negative_rate_pct=80.0,
        delayed_po_count=3,
    )
    assert best == 100.0
    assert worst < best
    assert 0.0 <= worst <= 100.0


def test_supplier_performance_identifies_delayed_vendors(db_session: Session):
    sups = get_supplier_performance(db_session)
    assert len(sups) >= 5
    # Sorted worst -> best
    assert sups[0]["reliability_score"] <= sups[-1]["reliability_score"]
    delayed = [s for s in sups if s["delayed_pos"] > 0]
    assert len(delayed) >= 1
