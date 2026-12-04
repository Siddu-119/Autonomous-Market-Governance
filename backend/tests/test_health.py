"""Tests for Milestone 1 health-check endpoint and SQLite setup."""

from pathlib import Path
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.sqlite import check_db_health, init_db
from app.main import create_app


def test_root_endpoint_returns_service_metadata(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["health_endpoint"] == "/api/health"
    assert data["simulation_mode"] == "academic-research-only"


def test_health_endpoint_returns_ok_and_sqlite_status(
    client: TestClient, test_settings: Settings
) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "ok"
    assert data["environment"] == "test"
    assert data["simulation_mode"] == "academic-research-only"
    assert data["database"]["connected"] is True
    assert data["database"]["schema_version"] == "0.1.0"
    assert Path(data["database"]["database_path"]) == test_settings.database_path
    assert test_settings.database_path.exists()


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "idempotent.db"
    init_db(db_file)
    init_db(db_file)
    health = check_db_health(db_file)
    assert health["connected"] is True
    assert health["schema_version"] == "0.1.0"


def test_health_endpoint_returns_503_when_db_uninitialized(tmp_path: Path) -> None:
    uninit_db = tmp_path / "missing_schema.db"
    settings = Settings(environment="test", database_path=uninit_db)
    # Build app without entering lifespan so init_db is skipped, and pre-create empty DB
    uninit_db.touch()
    app = create_app(settings)
    client = TestClient(app)

    response = client.get("/api/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"]["schema_version"] is None
