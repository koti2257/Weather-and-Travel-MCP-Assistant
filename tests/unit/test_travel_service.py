"""Unit tests for TravelService (OSM mock, fallback, and trip suitability scoring)."""

from __future__ import annotations

import httpx

from config.settings import Settings
from mcp_servers.travel_server.service import TravelService
from mcp_servers.weather_server.service import WeatherService
from models.weather_models import WeatherForecast


def _make_travel_transport(fail_osm: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if fail_osm:
            raise httpx.ConnectError("OSM unavailable", request=request)
        if "nominatim.openstreetmap.org" in str(request.url):
            return httpx.Response(200, json=[{"lat": "17.385", "lon": "78.4867"}])
        if "overpass-api.de" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "elements": [
                        {
                            "lat": 17.3616,
                            "lon": 78.4747,
                            "tags": {"name": "Charminar", "tourism": "attraction"},
                        },
                        {
                            "lat": 17.3713,
                            "lon": 78.4804,
                            "tags": {"name": "Salar Jung Museum", "tourism": "museum"},
                        },
                    ]
                },
            )
        if "geocoding-api.open-meteo.com" in str(request.url):
            name = request.url.params.get("name", "").lower()
            coords = (17.385, 78.4867) if "hyd" in name else (12.9716, 77.5946)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"name": name.title(), "latitude": coords[0], "longitude": coords[1]}
                    ]
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_search_tourist_places_live_osm(test_settings: Settings) -> None:
    async with httpx.AsyncClient(transport=_make_travel_transport()) as http:
        service = TravelService(settings=test_settings, http_client=http)
        res = await service.search_tourist_places("Hyderabad")

    assert res.data_source == "live"
    assert [p.name for p in res.places] == ["Charminar", "Salar Jung Museum"]
    assert res.places[0].outdoor is True
    assert res.places[1].outdoor is False


async def test_search_tourist_places_mock_fallback(test_settings: Settings) -> None:
    async with httpx.AsyncClient(transport=_make_travel_transport(fail_osm=True)) as http:
        service = TravelService(settings=test_settings, http_client=http)
        res = await service.search_tourist_places("Hyderabad", category="museum")

    assert res.data_source == "mock"
    assert any("Salar Jung" in p.name for p in res.places)


async def test_get_travel_information_computes_route(test_settings: Settings) -> None:
    async with httpx.AsyncClient(transport=_make_travel_transport()) as http:
        service = TravelService(settings=test_settings, http_client=http)
        route = await service.get_travel_information("Hyderabad", "Bengaluru")

    assert route.data_source == "derived"
    assert 490 <= route.distance_km <= 515
    assert "flight" in route.suggested_modes


async def test_estimate_trip_suitability_poor_weather_prefers_indoor(
    test_settings: Settings,
) -> None:
    class StormyWeather(WeatherService):
        async def get_weather_forecast(self, city: str, target_date=None) -> WeatherForecast:
            return WeatherForecast(
                city=city,
                resolved_location=city,
                date="2026-12-27",
                temp_min_c=24.0,
                temp_max_c=39.0,
                precipitation_probability_pct=85,
                precipitation_mm=20.0,
                wind_speed_max_kmh=40.0,
                uv_index_max=9.0,
                condition="Thunderstorm",
                data_source="live",
            )

    async with httpx.AsyncClient(transport=_make_travel_transport()) as http:
        service = TravelService(
            settings=test_settings,
            http_client=http,
            weather_service=StormyWeather(settings=test_settings, http_client=http),
        )
        res = await service.estimate_trip_suitability("Hyderabad", "2026-12-27")

    assert res.suitability == "poor"
    assert res.score_out_of_100 < 40
    assert "Salar Jung Museum" in res.recommended_activities
