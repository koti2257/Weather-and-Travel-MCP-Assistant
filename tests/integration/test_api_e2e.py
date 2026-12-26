"""End-to-end FastAPI tests with mocked MCP client and mocked LLM caller."""

from __future__ import annotations

import httpx

from agents.agent import LLMTurnResult, LLMToolCall, WeatherTravelAgent
from app.main import create_app
from config.settings import Settings
from mcp_client.client import MultiServerMCPClient, ServerStatus


class MockedMultiServerClient(MultiServerMCPClient):
    def __init__(self) -> None:
        super().__init__([])
        self.registry.register(
            server_name="weather",
            original_name="get_weather_forecast",
            description="Forecast tool",
            input_schema={"type": "object", "properties": {"city": {"type": "string"}}},
        )
        self._statuses["weather"] = ServerStatus(
            name="weather", transport="stdio", connected=True, tool_count=1
        )
        self._statuses["travel"] = ServerStatus(
            name="travel", transport="stdio", connected=True, tool_count=0
        )

    async def call_tool(self, tool_name: str, arguments=None, *, timeout=None):
        return {"city": "Hyderabad", "temp_max_c": 29.0, "data_source": "mock"}

    async def read_resource(self, server_name: str, uri: str):
        return ['{"ok": true}']

    async def get_prompt(self, server_name: str, prompt_name: str, arguments=None):
        return [{"role": "user", "text": f"Check {arguments.get('city', 'city')}"}]


async def test_fastapi_ui_health_tools_and_chat_e2e() -> None:
    settings = Settings(gemini_api_key="dummy-key")
    mcp_client = MockedMultiServerClient()
    state = {"calls": 0}

    async def fake_llm(contents, tools, system_prompt) -> LLMTurnResult:
        state["calls"] += 1
        if state["calls"] == 1:
            return LLMTurnResult(
                tool_calls=[LLMToolCall("weather__get_weather_forecast", {"city": "Hyderabad"})]
            )
        return LLMTurnResult(text="Mock forecast: 29°C max in Hyderabad (mock data).")

    agent = WeatherTravelAgent(mcp_client=mcp_client, llm_caller=fake_llm)
    app = create_app(settings=settings, mcp_client=mcp_client, agent=agent)

    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            ui_resp = await http.get("/")
            assert ui_resp.status_code == 200
            assert "Weather &amp; Travel MCP Studio" in ui_resp.text

            css_resp = await http.get("/static/styles.css")
            assert css_resp.status_code == 200

            health_resp = await http.get("/api/v1/health")
            assert health_resp.status_code == 200
            assert health_resp.json()["status"] == "ok"

            tools_resp = await http.get("/api/v1/tools")
            assert tools_resp.status_code == 200
            assert tools_resp.json()[0]["namespaced_name"] == "weather__get_weather_forecast"

            direct_resp = await http.post(
                "/api/v1/tools/call",
                json={"tool_name": "weather__get_weather_forecast", "arguments": {"city": "Hyderabad"}},
            )
            assert direct_resp.status_code == 200
            assert direct_resp.json()["result"]["city"] == "Hyderabad"

            res_resp = await http.post(
                "/api/v1/resources/read",
                json={"server_name": "weather", "uri": "weather://advisory-thresholds"},
            )
            assert res_resp.status_code == 200
            assert res_resp.json()["contents"] == ['{"ok": true}']

            prompt_resp = await http.post(
                "/api/v1/prompts/get",
                json={
                    "server_name": "weather",
                    "prompt_name": "weather_trip_brief",
                    "arguments": {"city": "Hyderabad", "date": "tomorrow"},
                },
            )
            assert prompt_resp.status_code == 200
            assert "Hyderabad" in prompt_resp.json()["messages"][0]["text"]

            chat_resp = await http.post(
                "/api/v1/chat",
                json={"query": "Check weather in Hyderabad tomorrow"},
            )
            assert chat_resp.status_code == 200
            body = chat_resp.json()
            assert body["tools_used"] == ["weather__get_weather_forecast"]
            assert "mock data" in body["answer"].lower()
