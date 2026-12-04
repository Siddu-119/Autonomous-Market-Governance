"""Pydantic v2 schemas for system health-check endpoints."""

from typing import Literal
from pydantic import BaseModel, Field


class DatabaseHealth(BaseModel):
    """SQLite database connectivity and schema status."""

    connected: bool = Field(description="Whether SQLite responded to a health query.")
    sqlite_version: str = Field(description="SQLite engine version string.")
    schema_version: str | None = Field(
        default=None,
        description="Initialized schema version from system_metadata.",
    )
    database_path: str = Field(description="Configured SQLite database file path.")
    initialized_tables: list[str] = Field(
        default_factory=list,
        description="Discovered initialized SQLite tables supporting system milestones.",
    )


class HealthResponse(BaseModel):
    """Top-level health-check payload returned by GET /api/health."""

    status: Literal["ok", "degraded"] = Field(description="Overall backend health status.")
    service: str = Field(description="Backend service name.")
    version: str = Field(description="Application semantic version.")
    environment: str = Field(description="Deployment/runtime environment.")
    simulation_mode: Literal["academic-research-only"] = Field(
        default="academic-research-only",
        description="Explicit indicator that this is an academic simulation only.",
    )
    timestamp: str = Field(description="UTC ISO-8601 response timestamp.")
    database: DatabaseHealth = Field(description="SQLite database health details.")
