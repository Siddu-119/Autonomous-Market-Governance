"""Shared pytest fixtures for Milestone 1 tests."""

from pathlib import Path
from typing import Iterator
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated settings pointing to a temporary SQLite database."""
    return Settings(
        environment="test",
        database_path=tmp_path / "test_governance.db",
    )


@pytest.fixture()
def client(test_settings: Settings) -> Iterator[TestClient]:
    """Provide a FastAPI TestClient with lifespan initialization."""
    app = create_app(test_settings)
    with TestClient(app) as test_client:
        yield test_client
