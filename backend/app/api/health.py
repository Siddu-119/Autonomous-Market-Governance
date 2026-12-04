"""Health-check API endpoint."""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.db.sqlite import check_db_health
from app.schemas.health import DatabaseHealth, HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check backend and SQLite health",
)
def get_health(settings: Settings = Depends(get_settings)) -> HealthResponse | JSONResponse:
    """Verify API availability and SQLite connectivity."""
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        db_info = check_db_health(settings.database_path)
        db_health = DatabaseHealth(**db_info)
        is_healthy = db_health.connected and db_health.schema_version is not None
        payload = HealthResponse(
            status="ok" if is_healthy else "degraded",
            service=settings.app_name,
            version=settings.app_version,
            environment=settings.environment,
            timestamp=now_iso,
            database=db_health,
        )
        if not is_healthy:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content=payload.model_dump(),
            )
        return payload
    except Exception:
        payload = HealthResponse(
            status="degraded",
            service=settings.app_name,
            version=settings.app_version,
            environment=settings.environment,
            timestamp=now_iso,
            database=DatabaseHealth(
                connected=False,
                sqlite_version="unknown",
                schema_version=None,
                database_path=str(settings.database_path),
            ),
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(),
        )
