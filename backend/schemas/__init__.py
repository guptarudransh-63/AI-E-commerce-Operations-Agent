"""Pydantic v2 request and response validation schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class InventoryAdjustmentRequest(BaseModel):
    product_id: int = Field(..., ge=1)
    movement_type: Literal["RECEIPT", "SALE", "ADJUSTMENT", "RETURN", "RESERVE", "RELEASE", "DAMAGE"]
    quantity_delta: int = Field(..., ge=-100000, le=100000)
    reason: str = Field(..., min_length=3, max_length=300)
    reference_type: str = Field(default="MANUAL_ADJUSTMENT", max_length=40)
    reference_id: str | None = Field(default=None, max_length=80)


class RecommendationDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    override_quantity: int | None = Field(default=None, ge=1, le=100000)
    note: str | None = Field(default=None, max_length=500)


class POStatusUpdateRequest(BaseModel):
    status: Literal["APPROVED", "ORDERED", "IN_TRANSIT", "DELAYED", "RECEIVED", "CANCELLED"]
    note: str | None = Field(default=None, max_length=500)


class ReviewAnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=4000)
    rating: int | None = Field(default=None, ge=1, le=5)


class ReviewCreateRequest(BaseModel):
    product_id: int = Field(..., ge=1)
    customer_name: str = Field(..., min_length=2, max_length=120)
    rating: int = Field(..., ge=1, le=5)
    title: str = Field(..., min_length=2, max_length=200)
    review_text: str = Field(..., min_length=5, max_length=4000)
    verified_purchase: bool = True


class EmailDraftGenerateRequest(BaseModel):
    supplier_id: int = Field(..., ge=1)
    purpose: Literal["replenishment", "delayed_po", "quality_complaint", "delivery_inquiry"]
    po_number: str | None = Field(default=None, max_length=64)
    sku: str | None = Field(default=None, max_length=64)
    context_note: str | None = Field(default=None, max_length=1000)


class EmailDraftUpdateRequest(BaseModel):
    subject: str | None = Field(default=None, min_length=3, max_length=250)
    body: str | None = Field(default=None, min_length=10, max_length=8000)


class EmailDraftDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    note: str | None = Field(default=None, max_length=500)


class AlertStatusUpdateRequest(BaseModel):
    status: Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]


class AssistantChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=8000)


class AssistantChatRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=2000)
    history: list[AssistantChatMessage] = Field(default_factory=list)
    force_offline: bool = False


class GenericMessageResponse(BaseModel):
    status: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
