"""Pytest fixtures providing isolated temp SQLite DB and FastAPI TestClient."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# Ensure test mode without touching any production/dev DB or external OpenAI key
os.environ["APP_ENV"] = "test"
os.environ["DEMO_MODE"] = "false"
os.environ["OPENAI_API_KEY"] = ""
os.environ["API_ACCESS_TOKEN"] = ""

from backend.config import get_settings
from backend.database import Base, get_db
from backend.main import create_app
from backend.seed import seed_demo_data


@pytest.fixture(scope="session")
def test_db_engine(tmp_path_factory: pytest.TempPathFactory):
    db_file: Path = tmp_path_factory.mktemp("db") / "test_control_tower.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    from backend import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSessionLocal() as db:
        seed_demo_data(db)
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(test_db_engine) -> Generator[Session, None, None]:
    connection = test_db_engine.connect()
    transaction = connection.begin()
    SessionLocal = sessionmaker(bind=connection, autoflush=False, autocommit=False, expire_on_commit=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    get_settings.cache_clear()
    app = create_app()

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
