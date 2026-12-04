"""Application configuration using Pydantic v2 settings."""

from pathlib import Path
from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "governance_sim.db"


class Settings(BaseSettings):
    """Runtime settings for the academic governance simulation backend."""

    model_config = SettingsConfigDict(
        env_prefix="AMG_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = Field(
        default="Autonomous Market Governance Simulation API",
        description="Human-readable service name.",
    )
    app_version: str = Field(default="0.1.0", description="Semantic version.")
    environment: str = Field(default="development", description="Runtime environment.")
    database_path: Path = Field(
        default=DEFAULT_DB_PATH,
        description="Filesystem path for the SQLite database.",
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        description="Allowed frontend origins for CORS.",
    )
    layer3_reset_auth_token: str | None = Field(
        default=None,
        description=(
            "Authorization token required to reactivate HALTED agents via "
            "POST /api/governance/interlocks/reset (set via AMG_LAYER3_RESET_AUTH_TOKEN)."
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
