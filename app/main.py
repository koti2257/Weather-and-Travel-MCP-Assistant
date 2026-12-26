"""FastAPI application entrypoint managing MCP lifecycle via lifespan."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents.agent import WeatherTravelAgent
from app.routes import router
from config.settings import Settings, get_settings
from mcp_client.client import MultiServerMCPClient

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    *,
    settings: Settings | None = None,
    mcp_client: MultiServerMCPClient | None = None,
    agent: WeatherTravelAgent | None = None,
) -> FastAPI:
    """Application factory (makes unit/integration testing effortless)."""
    resolved_settings = settings or get_settings()
    logging.basicConfig(level=resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = resolved_settings
        client = mcp_client or MultiServerMCPClient.from_config_file(
            resolved_settings.resolved_mcp_config_path,
            connect_timeout=resolved_settings.mcp_connect_timeout_seconds,
            tool_timeout=resolved_settings.mcp_tool_timeout_seconds,
        )
        # Connect to all configured MCP servers at startup (unless injected pre-connected).
        if mcp_client is None:
            await client.connect_all()

        app.state.mcp_client = client
        app.state.agent = agent or WeatherTravelAgent(
            mcp_client=client,
            gemini_api_key=resolved_settings.gemini_api_key,
            model_name=resolved_settings.gemini_model,
            max_iterations=resolved_settings.agent_max_iterations,
        )
        try:
            yield
        finally:
            if mcp_client is None:
                await client.close()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="0.1.0",
        description=(
            "Multi-server MCP Assistant powered by FastMCP, official MCP Python SDK, "
            "FastAPI, and Google Gemini."
        ),
        lifespan=lifespan,
    )
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def ui_home() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/v1", tags=["root"])
    async def api_info() -> dict:
        return {
            "app": resolved_settings.app_name,
            "ui": "/",
            "docs": "/docs",
            "health": "/api/v1/health",
            "tools": "/api/v1/tools",
            "resources": "/api/v1/resources",
            "prompts": "/api/v1/prompts",
            "chat": "/api/v1/chat",
        }

    return app


app = create_app()
