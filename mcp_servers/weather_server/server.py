"""Weather MCP Server built with FastMCP.

Exposes:
- Tools: get_current_weather, get_weather_forecast, get_weather_alerts
- Resource: weather://advisory-thresholds
- Prompt: weather_trip_brief

Run standalone via STDIO:
    python -m mcp_servers.weather_server.server
"""

from __future__ import annotations

import json
import sys

try:
    from mcp.server.mcpserver import MCPServer  # mcp >= 2.0
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer  # mcp < 2.0

from mcp_servers.weather_server.service import ADVISORY_THRESHOLDS, WeatherService

mcp = MCPServer("weather-mcp-server")
_service = WeatherService()


@mcp.tool()
async def get_current_weather(city: str) -> dict:
    """Get current live weather conditions for a city.

    Args:
        city: City name (e.g. 'Hyderabad', 'Bengaluru', 'London').
    """
    result = await _service.get_current_weather(city)
    return result.model_dump()


@mcp.tool()
async def get_weather_forecast(city: str, date: str = "tomorrow") -> dict:
    """Get the daily weather forecast for a city on a specific date.

    Args:
        city: City name (e.g. 'Hyderabad').
        date: Target date as 'YYYY-MM-DD', 'today', or 'tomorrow'.
    """
    result = await _service.get_weather_forecast(city, target_date=date)
    return result.model_dump()


@mcp.tool()
async def get_weather_alerts(city: str) -> dict:
    """Check derived weather advisories and safety alerts for a city today.

    Args:
        city: City name (e.g. 'Mumbai').
    """
    result = await _service.get_weather_alerts(city)
    return result.model_dump()


@mcp.resource("weather://advisory-thresholds")
def get_advisory_thresholds() -> str:
    """Return the threshold rules used to classify heat, rain, wind, and UV advisories."""
    return json.dumps(
        {
            "description": "Rule-based thresholds for derived weather advisories",
            "thresholds": ADVISORY_THRESHOLDS,
            "source_policy": "Advisories derived from Open-Meteo forecasts; not official alerts.",
        },
        indent=2,
    )


@mcp.prompt()
def weather_trip_brief(city: str, date: str = "tomorrow") -> str:
    """Reusable prompt template for requesting a concise weather-for-travel briefing."""
    return (
        f"Check the weather forecast for {city} on {date} and check any weather alerts. "
        "Summarize temperature range, rain probability, wind, UV risk, and clearly label "
        "whether the data is live, derived, or mock."
    )


def main() -> None:
    print("[weather-mcp-server] Starting over STDIO...", file=sys.stderr, flush=True)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
