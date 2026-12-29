"""Tests for customer review NLP sentiment & complaint topic analysis."""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.services.review_service import analyze_review_text, get_review_intelligence_summary


def test_sentiment_and_topic_classification():
    neg = analyze_review_text(
        "The box arrived crushed and poorly packed, and the battery drains fast and won't hold charge.",
        rating=1,
    )
    assert neg["sentiment_label"] == "NEGATIVE"
    assert "packaging_damage" in neg["topics"]
    assert "battery_issues" in neg["topics"]

    sizing = analyze_review_text(
        "Runs way too small and feels tight around the shoulders. Terrible sizing chart.",
        rating=2,
    )
    assert "sizing_fitting" in sizing["topics"]

    dur = analyze_review_text(
        "Flimsy plastic handle broke after one week. Very poor durability.",
        rating=1,
    )
    assert "product_durability" in dur["topics"]

    dly = analyze_review_text(
        "Severe shipping delay, package arrived late by 10 days.",
        rating=2,
    )
    assert "delivery_delays" in dly["topics"]

    pos = analyze_review_text(
        "Excellent quality and fast shipping! Very durable and fits great.",
        rating=5,
    )
    assert pos["sentiment_label"] == "POSITIVE"
    assert pos["topics"] == []


def test_review_intelligence_summary(db_session: Session):
    summary = get_review_intelligence_summary(db_session, days=90)
    assert summary["total_reviews"] >= 150
    assert summary["positive_pct"] + summary["neutral_pct"] + summary["negative_pct"] >= 99.0
    topic_map = {t["topic"]: t["count"] for t in summary["topic_counts"]}
    assert topic_map["battery_issues"] > 0
    assert topic_map["packaging_damage"] > 0
    assert topic_map["product_durability"] > 0
    assert topic_map["sizing_fitting"] > 0
