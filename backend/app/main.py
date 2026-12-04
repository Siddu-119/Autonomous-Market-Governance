"""FastAPI application entry point for the academic governance simulation."""

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.experiments import router as experiments_router
from app.api.governance import router as governance_router
from app.api.health import router as health_router
from app.api.simulation import router as simulation_router
from app.config import Settings, get_settings
from app.db.sqlite import init_db


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(resolved_settings.database_path)
        yield

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Academic research simulation for Governing Autonomous Market Agents. "
            "Not connected to real brokers and does not execute real trades."
        ),
        lifespan=lifespan,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: resolved_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health_router, prefix="/api")
    application.include_router(simulation_router, prefix="/api")
    application.include_router(governance_router, prefix="/api")
    application.include_router(experiments_router, prefix="/api")

    @application.get("/", tags=["meta"])
    def root() -> dict[str, str]:
        """Return basic service metadata."""
        return {
            "service": resolved_settings.app_name,
            "version": resolved_settings.app_version,
            "health_endpoint": "/api/health",
            "simulation_mode": "academic-research-only",
        }

    return application


app = create_app()
