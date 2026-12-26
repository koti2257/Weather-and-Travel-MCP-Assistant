"""Unit tests for WeatherTravelAgent ReAct loop (offline deterministic mock LLM)."""

from __future__ import annotations

from typing import Any, Dict, List

from agents.agent import LLMTurnResult, LLMToolCall, WeatherTravelAgent
from mcp_client.client import MultiServerMCPClient
from mcp_client.exceptions import MCPToolExecutionError
from mcp_client.registry import RegisteredTool


class FakeMCPClient(MultiServerMCPClient):
    def __init__(self, fail_tool: str | None = None) -> None:
        super().__init__([])
        self.fail_tool = fail_tool
        self.calls: List[tuple[str, Dict[str, Any]]] = []
        self.registry.register(
            server_name="weather",
            original_name="get_weather_forecast",
            description="Get weather forecast.",
            input_schema={"type": "object", "properties": {"city": {"type": "string"}}},
        )
        self.registry.register(
            server_name="travel",
            original_name="estimate_trip_suitability",
            description="Estimate trip suitability.",
            input_schema={"type": "object", "properties": {"city": {"type": "string"}}},
        )

    async def call_tool(self, tool_name: str, arguments=None, *, timeout=None) -> Any:
        self.calls.append((tool_name, arguments or {}))
        if self.fail_tool == tool_name:
            raise MCPToolExecutionError("Simulated MCP error")
        return {"tool": tool_name, "data_source": "mock", "ok": True}


async def test_agent_executes_multi_server_react_loop() -> None:
    mcp_client = FakeMCPClient()
    turn_counter = {"n": 0}

    async def fake_llm(contents, tools, system_prompt) -> LLMTurnResult:
        turn_counter["n"] += 1
        assert len(tools) == 2
        if turn_counter["n"] == 1:
            return LLMTurnResult(
                tool_calls=[
                    LLMToolCall("weather__get_weather_forecast", {"city": "Hyderabad"}),
                    LLMToolCall("travel__estimate_trip_suitability", {"city": "Hyderabad"}),
                ]
            )
        return LLMTurnResult(text="Hyderabad looks great for an outdoor trip tomorrow!")

    agent = WeatherTravelAgent(mcp_client=mcp_client, llm_caller=fake_llm, max_iterations=4)
    res = await agent.run("Weather in Hyderabad tomorrow for outdoor trip?")

    assert res.iterations == 2
    assert res.tools_used == [
        "weather__get_weather_forecast",
        "travel__estimate_trip_suitability",
    ]
    assert "great" in res.answer
    assert len(res.trace) == 3


async def test_agent_recovers_from_tool_error() -> None:
    mcp_client = FakeMCPClient(fail_tool="weather__get_weather_forecast")
    step = {"n": 0}

    async def fake_llm(contents, tools, system_prompt) -> LLMTurnResult:
        step["n"] += 1
        if step["n"] == 1:
            return LLMTurnResult(
                tool_calls=[LLMToolCall("weather__get_weather_forecast", {"city": "Nowhere"})]
            )
        # Verify observation error reached the LLM
        tool_obs = contents[-1]["responses"][0]
        assert tool_obs["is_error"] is True
        return LLMTurnResult(text="Sorry, I could not fetch weather for Nowhere.")

    agent = WeatherTravelAgent(mcp_client=mcp_client, llm_caller=fake_llm)
    res = await agent.run("Weather in Nowhere?")

    assert res.trace[0].is_error is True
    assert "could not fetch" in res.answer


async def test_agent_enforces_max_iterations() -> None:
    mcp_client = FakeMCPClient()

    async def infinite_tool_llm(contents, tools, system_prompt) -> LLMTurnResult:
        return LLMTurnResult(
            tool_calls=[LLMToolCall("weather__get_weather_forecast", {"city": "Hyderabad"})]
        )

    agent = WeatherTravelAgent(
        mcp_client=mcp_client, llm_caller=infinite_tool_llm, max_iterations=2
    )
    res = await agent.run("Keep checking weather forever")

    assert res.iterations == 2
    assert res.trace[-1].action == "max_iterations_reached"
