"""Unit tests for WeatherService (mocked HTTPX transport & fallback behavior)."""

from __future__ import annotations

import httpx

from config.settings import Settings
from mcp_servers.weather_server.service import WeatherService
from models.weather_models import WeatherForecast


def _make_mock_transport(fail: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            raise httpx.ConnectError("Network down", request=request)
        if "geocoding-api.open-meteo.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Hyderabad",
                            "admin1": "Telangana",
                            "country": "India",
                            "latitude": 17.385,
                            "longitude": 78.4867,
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "current": {
                    "time": "2026-12-26T14:00",
                    "temperature_2m": 28.4,
                    "apparent_temperature": 29.1,
                    "relative_humidity_2m": 45,
                    "wind_speed_10m": 10.2,
                    "weather_code": 2,
                    "is_day": 1,
                },
                "daily": {
                    "time": ["2026-12-27"],
                    "weather_code": [1],
                    "temperature_2m_min": [17.5],
                    "temperature_2m_max": [29.0],
                    "precipitation_sum": [0.0],
                    "precipitation_probability_max": [10],
                    "wind_speed_10m_max": [14.0],
                    "uv_index_max": [6.4],
                },
            },
        )

    return httpx.MockTransport(handler)


async def test_current_weather_live_response(test_settings: Settings) -> None:
    async with httpx.AsyncClient(transport=_make_mock_transport()) as http:
        service = WeatherService(settings=test_settings, http_client=http)
        res = await service.get_current_weather("Hyderabad")

    assert res.data_source == "live"
    assert res.temperature_c == 28.4
    assert res.condition == "Partly cloudy"
    assert "Telangana" in res.resolved_location


async def test_forecast_falls_back_to_flagged_mock_when_offline(
    test_settings: Settings,
) -> None:
    async with httpx.AsyncClient(transport=_make_mock_transport(fail=True)) as http:
        service = WeatherService(settings=test_settings, http_client=http)
        res = await service.get_weather_forecast("Hyderabad", target_date="2026-12-27")

    assert res.data_source == "mock"
    assert "MOCK DATA" in (res.note or "")


def test_derive_alerts_detects_heat_rain_and_storm() -> None:
    forecast = WeatherForecast(
        city="TestCity",
        resolved_location="TestCity",
        date="2026-06-15",
        temp_min_c=29.0,
        temp_max_c=40.0,
        precipitation_probability_pct=80,
        precipitation_mm=18.5,
        wind_speed_max_kmh=42.0,
        uv_index_max=9.5,
        condition="Thunderstorm",
        data_source="live",
    )
    alerts = WeatherService.derive_alerts_from_forecast(forecast)
    categories = {a.category for a in alerts}
    assert categories == {"heat", "rain", "wind", "uv", "storm"}
