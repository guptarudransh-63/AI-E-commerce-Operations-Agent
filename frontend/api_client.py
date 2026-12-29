"""HTTP client connecting the Streamlit Control Tower UI to the FastAPI backend."""

from __future__ import annotations

import os
from typing import Any

import httpx
import streamlit as st


def get_api_base_url() -> str:
    return st.session_state.get("api_base_url") or os.getenv("BACKEND_API_URL", "http://localhost:8000")


def _headers() -> dict[str, str]:
    headers = {
        "X-User-Role": st.session_state.get("user_role", "manager"),
        "X-Operator-Name": st.session_state.get("operator_name", "control_tower_manager"),
    }
    api_key = st.session_state.get("api_access_token") or os.getenv("API_ACCESS_TOKEN", "")
    if api_key:
        headers["X-API-Key"] = api_key
    return headers


def api_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = 45.0,
) -> tuple[dict[str, Any] | None, str | None]:
    """Perform a safe HTTP call and return (data, error_message)."""
    url = f"{get_api_base_url().rstrip('/')}{path}"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.request(method, url, params=params, json=json_body, headers=_headers())
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            return None, f"API {resp.status_code}: {detail}"
        return resp.json(), None
    except httpx.ConnectError:
        return None, (
            f"Cannot connect to FastAPI backend at `{get_api_base_url()}`. "
            "Start the backend with `uvicorn backend.main:app --port 8000`."
        )
    except httpx.TimeoutException:
        return None, f"Request timed out contacting `{url}`."
    except Exception as exc:
        return None, f"Unexpected API error: {exc}"


def api_get(path: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    return api_request("GET", path, params=params)


def api_post(path: str, json_body: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    return api_request("POST", path, json_body=json_body)


def api_patch(path: str, json_body: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    return api_request("PATCH", path, json_body=json_body)
