"""FastAPI entry point for the AI E-commerce Operations Control Tower."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.routes import (
    assistant,
    audit,
    dashboard,
    emails,
    forecasting,
    health,
    inventory,
    orders,
    replenishment,
    reviews,
    suppliers,
)
from backend.config import get_settings
from backend.database import init_db, session_scope
from backend.logging_config import configure_logging
from backend.seed import seed_demo_data

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        json_logs=(settings.app_env == "production"),
    )
    init_db()
    if settings.demo_mode:
        try:
            with session_scope() as db:
                result = seed_demo_data(db)
                if any(v > 0 for v in result.values()):
                    logger.info("Initial demo seed completed: %s", result)
        except Exception as exc:
            logger.exception("Failed during demo seeding: %s", exc)
    logger.info("Control Tower backend started (env=%s, ai_openai=%s)", settings.app_env, settings.openai_enabled)
    yield
    logger.info("Control Tower backend shutting down.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AI E-commerce Operations Agent — Control Tower API",
        version=settings.app_version,
        description=(
            "Enterprise API combining deterministic inventory & replenishment math, "
            "statistical time-series forecasting, NLP review intelligence, supplier scoring, "
            "grounded multi-agent AI orchestration, and human-in-the-loop approval workflows."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected internal error occurred."},
        )

    app.include_router(health.router)
    app.include_router(dashboard.router)
    app.include_router(inventory.router)
    app.include_router(forecasting.router)
    app.include_router(replenishment.router)
    app.include_router(orders.router)
    app.include_router(reviews.router)
    app.include_router(suppliers.router)
    app.include_router(emails.router)
    app.include_router(assistant.router)
    app.include_router(audit.router)

    @app.get("/", tags=["Root"])
    def root():
        return {
            "name": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "health": "/health",
        }

    return app


app = create_app()
