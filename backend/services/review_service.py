"""Customer Review Intelligence service using deterministic NLP sentiment and topic extraction."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload

from backend.models import CustomerReview, Product

TOPIC_KEYWORDS: dict[str, list[str]] = {
    "packaging_damage": [
        "packaging", "package", "box", "crushed", "dented", "ripped", "torn",
        "damaged box", "broken box", "bubble wrap", "scratched on arrival", "arrived broken",
        "arrived damaged", "leaked", "unsealed", "poorly packed", "cracked",
    ],
    "battery_issues": [
        "battery", "charge", "charging", "charger", "drains", "drain", "dead battery",
        "battery life", "won't hold charge", "dies fast", "overheating", "power",
        "short battery", "won't turn on", "battery died",
    ],
    "product_durability": [
        "broke", "broken", "durability", "durable", "flimsy", "cheap", "snap",
        "snapped", "stopped working", "fell apart", "tear", "peeling", "stitching",
        "cracked after", "malfunction", "defect", "defective", "fragile", "worn out",
        "zipper broke", "handle broke",
    ],
    "delivery_delays": [
        "late", "delay", "delayed", "slow shipping", "shipping", "delivery", "arrived late",
        "took forever", "weeks to arrive", "days late", "lost package", "missing package",
        "tracking", "carrier", "missed delivery", "slow delivery", "backorder",
    ],
    "sizing_fitting": [
        "size", "sizing", "fit", "fits", "fitting", "too small", "too large", "too big",
        "tight", "loose", "runs small", "runs large", "narrow", "wide", "short",
        "size chart", "uncomfortable fit", "wrong size", "too long",
    ],
}

POSITIVE_WORDS: set[str] = {
    "great", "excellent", "amazing", "awesome", "love", "loved", "perfect", "fantastic",
    "wonderful", "solid", "sturdy", "reliable", "fast", "quick", "comfortable", "smooth",
    "quality", "worth", "recommend", "recommended", "happy", "pleased", "satisfied",
    "superb", "best", "impressive", "durable", "crisp", "bright", "stylish", "sleek",
    "intuitive", "quiet", "long-lasting", "exceptional", "well-built", "value", "prompt",
}

NEGATIVE_WORDS: set[str] = {
    "bad", "terrible", "awful", "horrible", "worst", "hate", "hated", "disappointed",
    "disappointing", "broken", "broke", "defective", "defect", "flimsy", "cheap",
    "damaged", "crushed", "dented", "late", "delayed", "slow", "missing", "poor",
    "useless", "garbage", "junk", "return", "returned", "refund", "frustrating",
    "overheats", "drains", "dead", "tight", "loose", "wrong", "scratched", "ripped",
    "uncomfortable", "noisy", "failed", "fails", "fail", "stopped", "cracked",
    "unacceptable", "waste", "problem", "issue", "issues", "complaint", "faulty",
}

NEGATIONS: set[str] = {"not", "no", "never", "neither", "barely", "hardly", "without", "didn't", "doesn't", "wasn't", "isn't", "won't", "can't"}

TOPIC_LABELS: dict[str, str] = {
    "packaging_damage": "Packaging Damage",
    "battery_issues": "Battery Issues",
    "product_durability": "Product Durability",
    "delivery_delays": "Delivery Delays",
    "sizing_fitting": "Sizing & Fitting",
}

TOPIC_RECOMMENDATIONS: dict[str, str] = {
    "packaging_damage": "Audit carrier packaging standards, add double-wall inserts/void fill, and claim carrier transit damages.",
    "battery_issues": "Initiate QA batch inspection on battery cells/BMS firmware and file a quality complaint with the supplier.",
    "product_durability": "Request material stress-test logs from supplier and review defect rate threshold for corrective action.",
    "delivery_delays": "Review carrier SLA performance, switch regional lanes if needed, and communicate proactive ETAs.",
    "sizing_fitting": "Update PDP size chart measurements, add fit guidance ('runs small/large'), and verify factory grading specs.",
}


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def analyze_review_text(text: str, rating: int | None = None) -> dict[str, Any]:
    """Perform deterministic sentiment scoring and complaint topic extraction."""
    lower = text.lower()
    tokens = _tokenize(text)

    pos_hits = 0.0
    neg_hits = 0.0
    for idx, tok in enumerate(tokens):
        negated = idx > 0 and tokens[idx - 1] in NEGATIONS
        if idx > 1 and tokens[idx - 2] in NEGATIONS and tokens[idx - 1] in {"very", "really", "too", "that"}:
            negated = True

        if tok in POSITIVE_WORDS:
            if negated:
                neg_hits += 1.0
            else:
                pos_hits += 1.0
        elif tok in NEGATIVE_WORDS:
            if negated:
                pos_hits += 0.5
            else:
                neg_hits += 1.15

    # Detect complaint topics (only match phrases cleanly)
    detected_topics: list[str] = []
    topic_scores: dict[str, int] = {}
    for topic, keywords in TOPIC_KEYWORDS.items():
        hits = 0
        for kw in keywords:
            if " " in kw:
                if kw in lower:
                    hits += 2
            else:
                if re.search(rf"\b{re.escape(kw)}\b", lower):
                    hits += 1
        if hits > 0:
            detected_topics.append(topic)
            topic_scores[topic] = hits

    # Combine lexical polarity with optional star rating signal
    total_hits = pos_hits + neg_hits
    lex_score = (pos_hits - neg_hits) / total_hits if total_hits > 0 else 0.0

    # Avoid positive review mentioning "fast shipping" or "very durable" being tagged as a complaint topic
    is_positive_context = (rating is not None and rating >= 4) or (rating is None and lex_score > 0.25)
    if is_positive_context:
        filtered_topics: list[str] = []
        for t in detected_topics:
            if t == "delivery_delays" and re.search(r"\b(fast|quick|early|on time|prompt)\s+(shipping|delivery)\b", lower):
                continue
            if t == "product_durability" and re.search(r"\b(durable|solid|sturdy|well-built)\b", lower) and neg_hits < 1:
                continue
            if t == "sizing_fitting" and re.search(r"\b(fits?\s+(great|perfect|well|true to size)|true to size)\b", lower) and neg_hits < 1:
                continue
            if t == "battery_issues" and re.search(r"\b(great|amazing|long|solid|good)\s+battery\b", lower) and neg_hits < 1:
                continue
            if t == "packaging_damage" and re.search(r"\b(great|secure|well|nice)\s+(packaging|packed)\b", lower) and neg_hits < 1:
                continue
            filtered_topics.append(t)
        detected_topics = filtered_topics

    if rating is not None:
        rating_norm = (rating - 3) / 2.0  # -1.0 to +1.0
        score = round(0.55 * rating_norm + 0.45 * lex_score, 3)
    else:
        score = round(lex_score, 3)

    if score >= 0.15:
        label = "POSITIVE"
    elif score <= -0.15:
        label = "NEGATIVE"
    else:
        label = "NEUTRAL"

    return {
        "sentiment_label": label,
        "sentiment_score": max(-1.0, min(1.0, score)),
        "topics": detected_topics,
        "topic_labels": [TOPIC_LABELS[t] for t in detected_topics],
        "positive_hits": round(pos_hits, 2),
        "negative_hits": round(neg_hits, 2),
    }


def extract_top_negative_phrases(texts: list[str], top_n: int = 10) -> list[dict[str, Any]]:
    """Extract recurring unigrams/bigrams from negative reviews via TF-IDF."""
    clean = [t.strip() for t in texts if t and len(t.strip()) > 10]
    if len(clean) < 2:
        return []
    try:
        vec = TfidfVectorizer(
            stop_words="english",
            ngram_range=(1, 2),
            max_features=40,
            min_df=2,
        )
        matrix = vec.fit_transform(clean)
        scores = matrix.mean(axis=0).A1
        features = vec.get_feature_names_out()
        ranked = sorted(zip(features, scores), key=lambda x: x[1], reverse=True)[:top_n]
        return [{"phrase": p, "weight": round(float(w), 4)} for p, w in ranked]
    except Exception:
        return []


def list_reviews(
    db: Session,
    *,
    product_id: int | None = None,
    sentiment: str | None = None,
    topic: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    stmt = (
        select(CustomerReview)
        .options(joinedload(CustomerReview.product))
        .order_by(desc(CustomerReview.review_date))
    )
    if product_id is not None:
        stmt = stmt.where(CustomerReview.product_id == product_id)
    if sentiment:
        stmt = stmt.where(CustomerReview.sentiment_label == sentiment.upper())

    reviews = db.execute(stmt.limit(limit if not topic else 1000)).scalars().all()
    out: list[dict[str, Any]] = []
    for r in reviews:
        topics = r.topics or []
        if topic and topic not in topics:
            continue
        out.append(
            {
                "id": r.id,
                "product_id": r.product_id,
                "sku": r.product.sku if r.product else None,
                "product_name": r.product.name if r.product else None,
                "customer_name": r.customer_name,
                "rating": r.rating,
                "title": r.title,
                "review_text": r.review_text,
                "sentiment_label": r.sentiment_label,
                "sentiment_score": r.sentiment_score,
                "topics": topics,
                "topic_labels": [TOPIC_LABELS.get(t, t) for t in topics],
                "verified_purchase": r.verified_purchase,
                "review_date": r.review_date.isoformat(),
                "is_demo": r.is_demo,
            }
        )
        if len(out) >= limit:
            break
    return out


def get_review_intelligence_summary(db: Session, days: int = 90) -> dict[str, Any]:
    """Aggregate sentiment distribution, complaint topics, product patterns, and weekly trends."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    reviews = (
        db.execute(
            select(CustomerReview)
            .options(joinedload(CustomerReview.product).joinedload(Product.supplier))
            .where(CustomerReview.review_date >= cutoff)
            .order_by(CustomerReview.review_date)
        )
        .scalars()
        .all()
    )

    if not reviews:
        return {
            "total_reviews": 0,
            "avg_rating": 0.0,
            "avg_sentiment_score": 0.0,
            "positive_pct": 0.0,
            "neutral_pct": 0.0,
            "negative_pct": 0.0,
            "sentiment_distribution": {"POSITIVE": 0, "NEUTRAL": 0, "NEGATIVE": 0},
            "topic_counts": [],
            "product_complaint_patterns": [],
            "trend": [],
            "top_negative_phrases": [],
            "window_days": days,
        }

    sentiment_counts: Counter[str] = Counter()
    topic_counts: Counter[str] = Counter()
    neg_texts: list[str] = []
    by_product: dict[int, dict[str, Any]] = {}
    by_week: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"positive": 0, "neutral": 0, "negative": 0, "total": 0, "score_sum": 0.0}
    )

    for r in reviews:
        sentiment_counts[r.sentiment_label] += 1
        if r.sentiment_label == "NEGATIVE":
            neg_texts.append(f"{r.title} {r.review_text}")

        r_topics = r.topics or []
        for t in r_topics:
            topic_counts[t] += 1

        wk = r.review_date.strftime("%Y-W%W")
        by_week[wk][r.sentiment_label.lower()] += 1
        by_week[wk]["total"] += 1
        by_week[wk]["score_sum"] += r.sentiment_score

        if r.product_id not in by_product:
            by_product[r.product_id] = {
                "product_id": r.product_id,
                "sku": r.product.sku if r.product else f"PRD-{r.product_id}",
                "product_name": r.product.name if r.product else "Unknown",
                "category": r.product.category if r.product else "General",
                "supplier_id": r.product.supplier_id if r.product else None,
                "supplier_name": r.product.supplier.name if r.product and r.product.supplier else "Unknown",
                "review_count": 0,
                "negative_count": 0,
                "rating_sum": 0,
                "score_sum": 0.0,
                "topics": Counter(),
            }
        rec = by_product[r.product_id]
        rec["review_count"] += 1
        rec["rating_sum"] += r.rating
        rec["score_sum"] += r.sentiment_score
        if r.sentiment_label == "NEGATIVE":
            rec["negative_count"] += 1
        for t in r_topics:
            rec["topics"][t] += 1

    total = len(reviews)
    avg_rating = sum(r.rating for r in reviews) / total
    avg_score = sum(r.sentiment_score for r in reviews) / total

    topic_list = [
        {
            "topic": t,
            "label": TOPIC_LABELS.get(t, t),
            "count": topic_counts.get(t, 0),
            "share_pct": round((topic_counts.get(t, 0) / total) * 100, 1),
            "recommended_action": TOPIC_RECOMMENDATIONS.get(t, ""),
        }
        for t in TOPIC_KEYWORDS.keys()
    ]
    topic_list.sort(key=lambda x: x["count"], reverse=True)

    product_patterns = []
    for p in by_product.values():
        neg_rate = (p["negative_count"] / p["review_count"]) * 100 if p["review_count"] else 0.0
        top_topics = [TOPIC_LABELS.get(t, t) for t, _ in p["topics"].most_common(3)]
        product_patterns.append(
            {
                "product_id": p["product_id"],
                "sku": p["sku"],
                "product_name": p["product_name"],
                "category": p["category"],
                "supplier_id": p["supplier_id"],
                "supplier_name": p["supplier_name"],
                "review_count": p["review_count"],
                "negative_count": p["negative_count"],
                "negative_rate_pct": round(neg_rate, 1),
                "avg_rating": round(p["rating_sum"] / p["review_count"], 2),
                "avg_sentiment": round(p["score_sum"] / p["review_count"], 3),
                "top_topics": top_topics,
                "topic_breakdown": dict(p["topics"]),
            }
        )
    product_patterns.sort(key=lambda x: (x["negative_count"], x["negative_rate_pct"]), reverse=True)

    trend = [
        {
            "week": wk,
            "positive": vals["positive"],
            "neutral": vals["neutral"],
            "negative": vals["negative"],
            "total": vals["total"],
            "avg_sentiment": round(vals["score_sum"] / vals["total"], 3) if vals["total"] else 0.0,
        }
        for wk, vals in sorted(by_week.items())
    ]

    return {
        "total_reviews": total,
        "avg_rating": round(avg_rating, 2),
        "avg_sentiment_score": round(avg_score, 3),
        "positive_pct": round((sentiment_counts["POSITIVE"] / total) * 100, 1),
        "neutral_pct": round((sentiment_counts["NEUTRAL"] / total) * 100, 1),
        "negative_pct": round((sentiment_counts["NEGATIVE"] / total) * 100, 1),
        "sentiment_distribution": {
            "POSITIVE": sentiment_counts["POSITIVE"],
            "NEUTRAL": sentiment_counts["NEUTRAL"],
            "NEGATIVE": sentiment_counts["NEGATIVE"],
        },
        "topic_counts": topic_list,
        "product_complaint_patterns": product_patterns,
        "trend": trend,
        "top_negative_phrases": extract_top_negative_phrases(neg_texts),
        "window_days": days,
    }
