"""Shared pytest fixtures for unit and integration tests."""

from __future__ import annotations

import pytest

from config.settings import Settings


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        gemini_api_key="test-key-not-used",
        allow_mock_fallback=True,
        external_http_timeout_seconds=3.0,
        mcp_connect_timeout_seconds=5.0,
        mcp_tool_timeout_seconds=5.0,
    )
