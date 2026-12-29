"""Tests for API input validation, error handling, and dashboard endpoint."""

from __future__ import annotations


def test_dashboard_overview_endpoint(client):
    res = client.get("/api/v1/dashboard/overview?days=30")
    assert res.status_code == 200
    data = res.json()
    assert "kpis" in data
    assert data["kpis"]["total_orders"] > 0
    assert data["kpis"]["total_revenue"] > 0
    assert isinstance(data["insights"], list)


def test_api_validation_errors(client):
    # Invalid forecast horizon
    assert client.get("/api/v1/forecasting/portfolio?horizon=45").status_code == 400
    # Missing product
    assert client.get("/api/v1/forecasting/products/999999?horizon=7").status_code == 404
    # Invalid review rating
    assert client.post("/api/v1/reviews/analyze", json={"text": "Great!", "rating": 9}).status_code == 422
    # Empty assistant message
    assert client.post("/api/v1/assistant/chat", json={"message": " "}).status_code == 422
    # Invalid role header rejected on RBAC-protected route
    bad_role = client.post(
        "/api/v1/assistant/chat",
        json={"message": "stockout risk?"},
        headers={"X-User-Role": "superhacker"},
    )
    assert bad_role.status_code == 400
    # Invalid inventory adjustment movement type
    bad_adj = client.post(
        "/api/v1/inventory/adjust",
        json={"product_id": 1, "movement_type": "MAGIC", "quantity_delta": 5, "reason": "bad type"},
        headers={"X-User-Role": "operator"},
    )
    assert bad_adj.status_code == 422
