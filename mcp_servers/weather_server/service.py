"""Async weather service powered by Open-Meteo (free, no API key required).

If Open-Meteo is unreachable and ALLOW_MOCK_FALLBACK=true, returns clearly
labeled mock data (`data_source="mock"`) so development and testing remain smooth.
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from config.settings import Settings, get_settings
from models.weather_models import (
    CurrentWeather,
    WeatherAlert,
    WeatherAlertsResult,
    WeatherForecast,
)
from tools.validators import normalize_city, parse_target_date

# Always log to stderr so STDIO JSON-RPC stdout is never corrupted.
logger = logging.getLogger(__name__)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[weather-service] %(levelname)s: %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

WMO_WEATHER_CODES: Dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

ADVISORY_THRESHOLDS = {
    "extreme_heat_c": 38.0,
    "warm_c": 33.0,
    "high_rain_probability_pct": 60,
    "heavy_rain_mm": 10.0,
    "strong_wind_kmh": 35.0,
    "high_uv_index": 8.0,
}

MOCK_CITY_WEATHER: Dict[str, Dict[str, Any]] = {
    "hyderabad": {
        "resolved": "Hyderabad, Telangana, India",
        "lat": 17.385,
        "lon": 78.4867,
        "temp": 27.5,
        "temp_min": 18.0,
        "temp_max": 29.5,
        "humidity": 48,
        "wind": 12.0,
        "rain_prob": 15,
        "rain_mm": 0.0,
        "uv": 6.5,
        "condition": "Partly cloudy",
    },
    "bengaluru": {
        "resolved": "Bengaluru, Karnataka, India",
        "lat": 12.9716,
        "lon": 77.5946,
        "temp": 24.0,
        "temp_min": 17.0,
        "temp_max": 26.5,
        "humidity": 62,
        "wind": 14.5,
        "rain_prob": 40,
        "rain_mm": 2.4,
        "uv": 7.0,
        "condition": "Slight rain showers",
    },
    "mumbai": {
        "resolved": "Mumbai, Maharashtra, India",
        "lat": 19.076,
        "lon": 72.8777,
        "temp": 30.2,
        "temp_min": 24.5,
        "temp_max": 32.0,
        "humidity": 78,
        "wind": 22.0,
        "rain_prob": 65,
        "rain_mm": 12.0,
        "uv": 8.2,
        "condition": "Moderate rain",
    },
    "delhi": {
        "resolved": "New Delhi, Delhi, India",
        "lat": 28.6139,
        "lon": 77.209,
        "temp": 21.0,
        "temp_min": 10.5,
        "temp_max": 23.0,
        "humidity": 55,
        "wind": 9.5,
        "rain_prob": 10,
        "rain_mm": 0.0,
        "uv": 4.8,
        "condition": "Mainly clear",
    },
}


def decode_wmo_code(code: Optional[int]) -> str:
    if code is None:
        return "Unknown"
    return WMO_WEATHER_CODES.get(int(code), f"Weather code {code}")


class WeatherService:
    """Fetches real weather from Open-Meteo with explicit mock fallback."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = http_client

    async def _get_json(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        headers = {"User-Agent": self.settings.http_user_agent}
        timeout = self.settings.external_http_timeout_seconds
        if self._external_client is not None:
            resp = await self._external_client.get(
                url, params=params, headers=headers, timeout=timeout
            )
            resp.raise_for_status()
            return resp.json()

        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()

    async def geocode_city(self, city: str) -> Tuple[float, float, str]:
        data = await self._get_json(
            GEOCODING_URL,
            {"name": city, "count": 1, "language": "en", "format": "json"},
        )
        results = data.get("results") or []
        if not results:
            raise ValueError(f"Could not find geographic coordinates for city: {city!r}")
        top = results[0]
        parts = [top.get("name"), top.get("admin1"), top.get("country")]
        resolved = ", ".join(p for p in parts if p)
        return float(top["latitude"]), float(top["longitude"]), resolved

    def _mock_profile(self, city: str) -> Dict[str, Any]:
        key = city.lower().split(",")[0].strip()
        if key in MOCK_CITY_WEATHER:
            return MOCK_CITY_WEATHER[key]
        return {
            "resolved": f"{city} (mock fallback location)",
            "lat": 20.5937,
            "lon": 78.9629,
            "temp": 26.0,
            "temp_min": 19.0,
            "temp_max": 28.5,
            "humidity": 52,
            "wind": 11.0,
            "rain_prob": 20,
            "rain_mm": 0.0,
            "uv": 6.0,
            "condition": "Partly cloudy",
        }

    async def get_current_weather(self, city: str) -> CurrentWeather:
        clean_city = normalize_city(city)
        try:
            lat, lon, resolved = await self.geocode_city(clean_city)
            data = await self._get_json(
                FORECAST_URL,
                {
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "is_day,weather_code,wind_speed_10m"
                    ),
                    "timezone": "auto",
                },
            )
            current = data["current"]
            return CurrentWeather(
                city=clean_city,
                resolved_location=resolved,
                latitude=round(lat, 4),
                longitude=round(lon, 4),
                temperature_c=float(current["temperature_2m"]),
                feels_like_c=float(current["apparent_temperature"]),
                humidity_pct=int(current["relative_humidity_2m"]),
                wind_speed_kmh=float(current["wind_speed_10m"]),
                condition=decode_wmo_code(current.get("weather_code")),
                is_day=bool(current.get("is_day", 1)),
                observed_at=str(current.get("time", datetime.now(timezone.utc).isoformat())),
                data_source="live",
                note="Live weather data from Open-Meteo.",
            )
        except httpx.HTTPError as exc:
            if not self.settings.allow_mock_fallback:
                raise RuntimeError(f"Weather API error for {clean_city}: {exc}") from exc
            logger.warning("Open-Meteo unavailable (%s); returning MOCK data.", exc)
            profile = self._mock_profile(clean_city)
            return CurrentWeather(
                city=clean_city,
                resolved_location=profile["resolved"],
                latitude=profile["lat"],
                longitude=profile["lon"],
                temperature_c=profile["temp"],
                feels_like_c=profile["temp"] + 0.8,
                humidity_pct=profile["humidity"],
                wind_speed_kmh=profile["wind"],
                condition=profile["condition"],
                is_day=True,
                observed_at=datetime.now(timezone.utc).isoformat(),
                data_source="mock",
                note="MOCK DATA: Open-Meteo API could not be reached. Do not treat as live.",
            )

    async def get_weather_forecast(
        self, city: str, target_date: Optional[str] = None
    ) -> WeatherForecast:
        clean_city = normalize_city(city)
        parsed_date = parse_target_date(target_date)
        iso_date = parsed_date.isoformat()
        try:
            lat, lon, resolved = await self.geocode_city(clean_city)
            data = await self._get_json(
                FORECAST_URL,
                {
                    "latitude": lat,
                    "longitude": lon,
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_sum,precipitation_probability_max,"
                        "wind_speed_10m_max,uv_index_max"
                    ),
                    "start_date": iso_date,
                    "end_date": iso_date,
                    "timezone": "auto",
                },
            )
            daily = data["daily"]
            if not daily.get("time"):
                raise ValueError(
                    f"No forecast available for {iso_date}. Open-Meteo supports ~16 days ahead."
                )
            return WeatherForecast(
                city=clean_city,
                resolved_location=resolved,
                date=iso_date,
                temp_min_c=float(daily["temperature_2m_min"][0]),
                temp_max_c=float(daily["temperature_2m_max"][0]),
                precipitation_probability_pct=int(
                    daily["precipitation_probability_max"][0] or 0
                ),
                precipitation_mm=float(daily["precipitation_sum"][0] or 0.0),
                wind_speed_max_kmh=float(daily["wind_speed_10m_max"][0] or 0.0),
                uv_index_max=(
                    float(daily["uv_index_max"][0])
                    if daily.get("uv_index_max") and daily["uv_index_max"][0] is not None
                    else None
                ),
                condition=decode_wmo_code(daily["weather_code"][0]),
                data_source="live",
                note="Live daily forecast from Open-Meteo.",
            )
        except httpx.HTTPError as exc:
            if not self.settings.allow_mock_fallback:
                raise RuntimeError(f"Forecast API error for {clean_city}: {exc}") from exc
            logger.warning("Open-Meteo unavailable (%s); returning MOCK forecast.", exc)
            profile = self._mock_profile(clean_city)
            return WeatherForecast(
                city=clean_city,
                resolved_location=profile["resolved"],
                date=iso_date,
                temp_min_c=profile["temp_min"],
                temp_max_c=profile["temp_max"],
                precipitation_probability_pct=profile["rain_prob"],
                precipitation_mm=profile["rain_mm"],
                wind_speed_max_kmh=profile["wind"],
                uv_index_max=profile["uv"],
                condition=profile["condition"],
                data_source="mock",
                note="MOCK DATA: Open-Meteo API could not be reached. Do not treat as live.",
            )

    @staticmethod
    def derive_alerts_from_forecast(forecast: WeatherForecast) -> List[WeatherAlert]:
        alerts: List[WeatherAlert] = []
        if forecast.temp_max_c >= ADVISORY_THRESHOLDS["extreme_heat_c"]:
            alerts.append(
                WeatherAlert(
                    severity="warning",
                    category="heat",
                    headline=f"Extreme heat forecast ({forecast.temp_max_c}°C)",
                    recommendation="Avoid midday outdoor exposure; carry water and electrolyte packs.",
                )
            )
        elif forecast.temp_max_c >= ADVISORY_THRESHOLDS["warm_c"]:
            alerts.append(
                WeatherAlert(
                    severity="advisory",
                    category="heat",
                    headline=f"Warm daytime peak ({forecast.temp_max_c}°C)",
                    recommendation="Schedule outdoor sightseeing for early morning or late afternoon.",
                )
            )

        if (
            forecast.precipitation_probability_pct
            >= ADVISORY_THRESHOLDS["high_rain_probability_pct"]
            or forecast.precipitation_mm >= ADVISORY_THRESHOLDS["heavy_rain_mm"]
        ):
            alerts.append(
                WeatherAlert(
                    severity="warning" if forecast.precipitation_mm >= 10.0 else "advisory",
                    category="rain",
                    headline=(
                        f"Elevated rain risk ({forecast.precipitation_probability_pct}% chance, "
                        f"{forecast.precipitation_mm} mm)"
                    ),
                    recommendation="Pack rain gear and keep indoor backup attractions ready.",
                )
            )

        if forecast.wind_speed_max_kmh >= ADVISORY_THRESHOLDS["strong_wind_kmh"]:
            alerts.append(
                WeatherAlert(
                    severity="advisory",
                    category="wind",
                    headline=f"Strong wind gusts ({forecast.wind_speed_max_kmh} km/h)",
                    recommendation="Use caution near waterfronts, rooftops, and tall trees.",
                )
            )

        if (
            forecast.uv_index_max is not None
            and forecast.uv_index_max >= ADVISORY_THRESHOLDS["high_uv_index"]
        ):
            alerts.append(
                WeatherAlert(
                    severity="advisory",
                    category="uv",
                    headline=f"High UV index ({forecast.uv_index_max})",
                    recommendation="Wear SPF 30+ sunscreen, sunglasses, and a hat.",
                )
            )

        if "thunderstorm" in forecast.condition.lower():
            alerts.append(
                WeatherAlert(
                    severity="warning",
                    category="storm",
                    headline="Thunderstorm risk detected",
                    recommendation="Defer exposed outdoor activities until skies clear.",
                )
            )
        return alerts

    async def get_weather_alerts(self, city: str) -> WeatherAlertsResult:
        """Derive threshold-based weather advisories from today's forecast.

        Note: Open-Meteo does not include official government-issued warnings, so
        these advisories are explicitly flagged as `derived` (or `mock` on fallback).
        """
        forecast = await self.get_weather_forecast(city, target_date="today")
        alerts = self.derive_alerts_from_forecast(forecast)
        source = "mock" if forecast.data_source == "mock" else "derived"
        note = (
            "MOCK DATA: Derived from mock forecast because Open-Meteo was unreachable."
            if source == "mock"
            else (
                "Derived threshold-based advisories from live Open-Meteo forecast "
                "(not official government severe-weather bulletins)."
            )
        )
        return WeatherAlertsResult(
            city=forecast.city,
            resolved_location=forecast.resolved_location,
            alerts=alerts,
            data_source=source,
            note=note,
        )
