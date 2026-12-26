"""Integration tests for MultiServerMCPClient and ToolRegistry behavior."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict

import pytest

from mcp_client.client import MCPServerConfig, MultiServerMCPClient
from mcp_client.exceptions import MCPTimeoutError, MCPToolNotFoundError
from mcp_client.registry import ToolRegistry


class FakeSession:
    def __init__(self, tools: list[dict], *, delay_seconds: float = 0.0) -> None:
        self._tools = tools
        self._delay = delay_seconds

    async def list_tools(self) -> Any:
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name=t["name"],
                    description=t["description"],
                    inputSchema=t["schema"],
                )
                for t in self._tools
            ]
        )

    async def call_tool(self, name: str, args: Dict[str, Any]) -> Any:
        if self._delay:
            await asyncio.sleep(self._delay)
        return SimpleNamespace(
            isError=False,
            structuredContent=None,
            content=[SimpleNamespace(text=json.dumps({"called": name, "args": args}))],
        )


def test_registry_handles_collisions_with_namespacing() -> None:
    reg = ToolRegistry()
    reg.register(server_name="weather", original_name="ping", description="Weather ping")
    reg.register(server_name="travel", original_name="ping", description="Travel ping")

    assert reg.resolve("weather__ping").server_name == "weather"
    assert reg.resolve("travel__ping").server_name == "travel"

    with pytest.raises(MCPToolNotFoundError):
        reg.resolve("ping")  # ambiguous without namespace


async def test_multi_server_routing_and_unknown_tool() -> None:
    client = MultiServerMCPClient([], tool_timeout=2.0)
    client._sessions["weather"] = FakeSession(
        [{"name": "get_current_weather", "description": "Weather", "schema": {}}]
    )
    client._sessions["travel"] = FakeSession(
        [{"name": "search_tourist_places", "description": "Places", "schema": {}}]
    )
    await client.discover_server_tools("weather")
    await client.discover_server_tools("travel")

    weather_res = await client.call_tool("weather__get_current_weather", {"city": "Hyderabad"})
    travel_res = await client.call_tool("search_tourist_places", {"city": "Hyderabad"})

    assert weather_res == {"called": "get_current_weather", "args": {"city": "Hyderabad"}}
    assert travel_res == {"called": "search_tourist_places", "args": {"city": "Hyderabad"}}

    with pytest.raises(MCPToolNotFoundError):
        await client.call_tool("does_not_exist", {})


async def test_tool_invocation_timeout_raises_mcp_timeout() -> None:
    client = MultiServerMCPClient([], tool_timeout=0.05)
    client._sessions["slow"] = FakeSession(
        [{"name": "slow_op", "description": "Slow", "schema": {}}],
        delay_seconds=0.3,
    )
    await client.discover_server_tools("slow")

    with pytest.raises(MCPTimeoutError):
        await client.call_tool("slow__slow_op", {})


async def test_connection_failure_is_isolated_per_server() -> None:
    configs = [
        MCPServerConfig(name="bad_transport", transport="unsupported"),
    ]
    client = MultiServerMCPClient(configs)
    statuses = await client.connect_all()
    await client.close()

    assert statuses["bad_transport"].connected is False
    assert "Unsupported MCP transport" in (statuses["bad_transport"].error or "")
