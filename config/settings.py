"""Application settings loaded from environment variables and .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Strongly typed runtime configuration for the entire assistant."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini API
    gemini_api_key: str = Field(default="", description="Google AI Studio API key")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")

    # FastAPI server
    app_name: str = Field(default="Weather and Travel MCP Assistant")
    app_env: str = Field(default="development")
    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = Field(default="INFO")

    # Agent loop limits
    agent_max_iterations: int = Field(default=6, ge=1, le=15)

    # MCP client settings
    mcp_server_config_path: str = Field(default="config/mcp_servers.json")
    mcp_connect_timeout_seconds: float = Field(default=15.0, gt=0)
    mcp_tool_timeout_seconds: float = Field(default=20.0, gt=0)

    # External API controls
    external_http_timeout_seconds: float = Field(default=10.0, gt=0)
    http_user_agent: str = Field(
        default="WeatherTravelMCPAssistant/1.0 (learning-project)"
    )
    allow_mock_fallback: bool = Field(default=True)

    @property
    def resolved_mcp_config_path(self) -> Path:
        path = Path(self.mcp_server_config_path)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
