"""Real STDIO integration test against both MCP servers (requires `mcp` installed)."""

from __future__ import annotations

import importlib.util

import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None,
    reason="Install `mcp` package (`pip install -r requirements.txt`) to run live STDIO tests.",
)


async def test_connect_discover_and_call_both_mcp_servers_over_stdio() -> None:
    from config.settings import get_settings
    from mcp_client.client import MultiServerMCPClient

    settings = get_settings()
    async with MultiServerMCPClient.from_config_file(
        settings.resolved_mcp_config_path
    ) as client:
        statuses = {s.name: s for s in client.get_statuses()}
        assert statuses["weather"].connected is True
        assert statuses["travel"].connected is True

        names = {t.namespaced_name for t in client.get_discovered_tools()}
        assert "weather__get_current_weather" in names
        assert "weather__get_weather_forecast" in names
        assert "weather__get_weather_alerts" in names
        assert "travel__search_tourist_places" in names
        assert "travel__search_nearby_attractions" in names
        assert "travel__get_travel_information" in names
        assert "travel__estimate_trip_suitability" in names

        resources = await client.list_resources()
        assert len(resources) >= 2

        prompts = await client.list_prompts()
        assert len(prompts) >= 2
