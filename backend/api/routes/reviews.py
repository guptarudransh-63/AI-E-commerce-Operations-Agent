"""Customer review NLP intelligence endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import CustomerReview, Product
from backend.schemas import ReviewAnalyzeRequest, ReviewCreateRequest
from backend.security import Actor, require_role
from backend.services.audit_service import log_audit_event
from backend.services.review_service import (
    analyze_review_text,
    get_review_intelligence_summary,
    list_reviews,
)

router = APIRouter(prefix="/api/v1/reviews", tags=["Customer Reviews"])


@router.get("")
def get_reviews(
    product_id: int | None = Query(default=None, ge=1),
    sentiment: str | None = Query(default=None),
    topic: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {
        "reviews": list_reviews(
            db,
            product_id=product_id,
            sentiment=sentiment,
            topic=topic,
            limit=limit,
        )
    }


@router.get("/summary")
def reviews_summary(
    days: int = Query(default=90, ge=7, le=365),
    db: Session = Depends(get_db),
):
    return get_review_intelligence_summary(db, days=days)


@router.post("/analyze")
def analyze_text(payload: ReviewAnalyzeRequest):
    return analyze_review_text(payload.text, rating=payload.rating)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_review(
    payload: ReviewCreateRequest,
    actor: Actor = Depends(require_role("operator")),
    db: Session = Depends(get_db),
):
    product = db.execute(select(Product).where(Product.id == payload.product_id)).scalar_one_or_none()
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")

    analysis = analyze_review_text(f"{payload.title}. {payload.review_text}", rating=payload.rating)
    review = CustomerReview(
        product_id=payload.product_id,
        customer_name=payload.customer_name,
        rating=payload.rating,
        title=payload.title,
        review_text=payload.review_text,
        sentiment_label=analysis["sentiment_label"],
        sentiment_score=analysis["sentiment_score"],
        topics=analysis["topics"],
        verified_purchase=payload.verified_purchase,
        review_date=datetime.now(timezone.utc),
        is_demo=False,
    )
    db.add(review)
    db.flush()
    log_audit_event(
        db,
        actor=actor.name,
        actor_role=actor.role,
        action="REVIEW_CREATED",
        entity_type="REVIEW",
        entity_id=review.id,
        summary=f"Added review for {product.sku}: {analysis['sentiment_label']} ({payload.rating}/5).",
    )
    db.commit()
    db.refresh(review)
    return {
        "id": review.id,
        "product_id": review.product_id,
        "sentiment_label": review.sentiment_label,
        "sentiment_score": review.sentiment_score,
        "topics": review.topics,
    }
