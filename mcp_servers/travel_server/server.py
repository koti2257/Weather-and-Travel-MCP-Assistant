"""Travel Information MCP Server built with FastMCP.

Exposes:
- Tools: search_tourist_places, search_nearby_attractions,
         get_travel_information, estimate_trip_suitability
- Resource: travel://packing-checklist/outdoor
- Prompt: day_trip_planner_prompt

Run standalone via STDIO:
    python -m mcp_servers.travel_server.server
"""

from __future__ import annotations

import json
import sys

try:
    from mcp.server.mcpserver import MCPServer  # mcp >= 2.0
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer  # mcp < 2.0

from mcp_servers.travel_server.service import OUTDOOR_PACKING_CHECKLIST, TravelService

mcp = MCPServer("travel-mcp-server")
_service = TravelService()


@mcp.tool()
async def search_tourist_places(city: str, limit: int = 5) -> dict:
    """Search top tourist places and landmarks in a city.

    Args:
        city: City name (e.g. 'Hyderabad', 'Bengaluru').
        limit: Maximum number of places to return (default 5).
    """
    clamped = max(1, min(int(limit), 15))
    result = await _service.search_tourist_places(city, category="all", limit=clamped)
    return result.model_dump()


@mcp.tool()
async def search_nearby_attractions(city: str, category: str = "nature") -> dict:
    """Search attractions in a city filtered by category.

    Args:
        city: City name (e.g. 'Hyderabad').
        category: Category filter such as 'historical', 'nature', 'museum', 'viewpoint', 'food', or 'lake'.
    """
    result = await _service.search_tourist_places(city, category=category, limit=6)
    return result.model_dump()


@mcp.tool()
async def get_travel_information(source: str, destination: str) -> dict:
    """Get approximate distance, drive time, and transport mode suggestions between two cities.

    Args:
        source: Origin city (e.g. 'Hyderabad').
        destination: Destination city (e.g. 'Bengaluru').
    """
    result = await _service.get_travel_information(source, destination)
    return result.model_dump()


@mcp.tool()
async def estimate_trip_suitability(city: str, date: str = "tomorrow") -> dict:
    """Estimate whether weather conditions on a given date are suitable for an outdoor trip.

    Args:
        city: Destination city (e.g. 'Hyderabad').
        date: Target date as 'YYYY-MM-DD', 'today', or 'tomorrow'.
    """
    result = await _service.estimate_trip_suitability(city, target_date=date)
    return result.model_dump()


@mcp.resource("travel://packing-checklist/outdoor")
def get_outdoor_packing_checklist() -> str:
    """Return a practical packing checklist for a one-day outdoor trip."""
    return json.dumps(OUTDOOR_PACKING_CHECKLIST, indent=2)


@mcp.prompt()
def day_trip_planner_prompt(city: str, date: str = "tomorrow") -> str:
    """Reusable prompt template for generating a weather-aware day-trip itinerary."""
    return (
        f"Plan a one-day trip to {city} on {date}. Check weather forecast, trip suitability, "
        "and recommend 3–4 attractions (with indoor backups if rain or extreme heat is expected). "
        "Clearly mention whether data came from live APIs, derived logic, or mock fallbacks."
    )


def main() -> None:
    print("[travel-mcp-server] Starting over STDIO...", file=sys.stderr, flush=True)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
