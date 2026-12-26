"""Async travel information service using free, key-free public APIs.

Uses:
- OpenStreetMap Nominatim (geocoding)
- OpenStreetMap Overpass API (real nearby tourist POIs)
- Open-Meteo (for standalone trip suitability weather check)

Falls back to clearly labeled mock data (`data_source="mock"`) when external
APIs are unreachable and ALLOW_MOCK_FALLBACK=true.
"""

from __future__ import annotations

import logging
import sys
from typing import Any, Dict, List, Optional

import httpx

from config.settings import Settings, get_settings
from mcp_servers.weather_server.service import WeatherService
from models.travel_models import (
    PlaceInfo,
    TouristPlacesResult,
    TravelRouteInfo,
    TripSuitabilityResult,
)
from tools.validators import (
    estimate_drive_hours,
    haversine_km,
    normalize_city,
    parse_target_date,
)

logger = logging.getLogger(__name__)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("[travel-service] %(levelname)s: %(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

CATEGORY_OSM_FILTERS: Dict[str, List[str]] = {
    "all": ['node["tourism"~"attraction|museum|viewpoint|monument|theme_park"]'],
    "historical": ['node["historic"~"monument|castle|fort|memorial|ruins"]'],
    "nature": ['node["leisure"~"park|garden|nature_reserve"]'],
    "museum": ['node["tourism"="museum"]'],
    "viewpoint": ['node["tourism"="viewpoint"]'],
    "food": ['node["amenity"~"restaurant|cafe"]'],
    "lake": ['way["natural"="water"]'],
}

MOCK_PLACES: Dict[str, List[PlaceInfo]] = {
    "hyderabad": [
        PlaceInfo(
            name="Charminar",
            category="historical",
            description="Iconic 16th-century monument and bustling Old City bazaar hub.",
            outdoor=True,
            latitude=17.3616,
            longitude=78.4747,
        ),
        PlaceInfo(
            name="Golconda Fort",
            category="historical",
            description="Hilltop citadel famous for acoustics, architecture, and sunset views.",
            outdoor=True,
            latitude=17.3833,
            longitude=78.4011,
        ),
        PlaceInfo(
            name="Hussain Sagar Lake & Necklace Road",
            category="nature",
            description="Scenic urban lake popular for evening walks and boat rides.",
            outdoor=True,
            latitude=17.4239,
            longitude=78.4738,
        ),
        PlaceInfo(
            name="Salar Jung Museum",
            category="museum",
            description="One of India's largest art and antique museums — great indoor backup.",
            outdoor=False,
            latitude=17.3713,
            longitude=78.4804,
        ),
        PlaceInfo(
            name="KBR National Park",
            category="nature",
            description="Shaded walking trails and urban greenery ideal for mornings.",
            outdoor=True,
            latitude=17.4319,
            longitude=78.4227,
        ),
    ],
    "bengaluru": [
        PlaceInfo(
            name="Lalbagh Botanical Garden",
            category="nature",
            description="Historic 240-acre botanical garden with glasshouse and lake trails.",
            outdoor=True,
            latitude=12.9507,
            longitude=77.5848,
        ),
        PlaceInfo(
            name="Cubbon Park",
            category="nature",
            description="Expansive green lung in central Bengaluru great for walking.",
            outdoor=True,
            latitude=12.9764,
            longitude=77.5929,
        ),
        PlaceInfo(
            name="Bangalore Palace",
            category="historical",
            description="Tudor-style palace with ornate interiors and landscaped grounds.",
            outdoor=False,
            latitude=12.9988,
            longitude=77.5921,
        ),
        PlaceInfo(
            name="Visvesvaraya Industrial & Technological Museum",
            category="museum",
            description="Interactive science museum — ideal if it rains.",
            outdoor=False,
            latitude=12.9752,
            longitude=77.5963,
        ),
    ],
    "mumbai": [
        PlaceInfo(
            name="Gateway of India",
            category="historical",
            description="Waterfront arch monument overlooking the Arabian Sea.",
            outdoor=True,
            latitude=18.922,
            longitude=72.8347,
        ),
        PlaceInfo(
            name="Marine Drive",
            category="viewpoint",
            description="Famous coastal promenade ideal for sunset strolls.",
            outdoor=True,
            latitude=18.943,
            longitude=72.8238,
        ),
        PlaceInfo(
            name="Chhatrapati Shivaji Maharaj Vastu Sangrahalaya",
            category="museum",
            description="Grand heritage museum showcasing Indian art and history.",
            outdoor=False,
            latitude=18.9269,
            longitude=72.8326,
        ),
    ],
}

OUTDOOR_PACKING_CHECKLIST = {
    "essentials": [
        "Refillable water bottle (at least 1L)",
        "Comfortable walking shoes",
        "Portable phone charger / power bank",
        "Digital & physical ID / payment card",
    ],
    "sun_protection": ["SPF 30+ sunscreen", "Sunglasses", "Cap or wide-brim hat"],
    "rain_backup": ["Compact umbrella or light rain poncho", "Waterproof pouch for phone"],
    "safety": ["Basic first-aid strip/bandages", "Share live itinerary with a friend/family"],
}


class TravelService:
    """Provides real POI/route data with transparent mock fallbacks."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        weather_service: Optional[WeatherService] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = http_client
        self.weather_service = weather_service or WeatherService(
            settings=self.settings, http_client=http_client
        )

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> Any:
        headers = {"User-Agent": self.settings.http_user_agent}
        timeout = self.settings.external_http_timeout_seconds
        if self._external_client is not None:
            resp = await self._external_client.request(
                method, url, params=params, data=data, headers=headers, timeout=timeout
            )
            resp.raise_for_status()
            return resp.json()

        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            resp = await client.request(method, url, params=params, data=data)
            resp.raise_for_status()
            return resp.json()

    async def _geocode_osm(self, place: str) -> Optional[Dict[str, float]]:
        results = await self._request_json(
            "GET",
            NOMINATIM_URL,
            params={"q": place, "format": "json", "limit": 1},
        )
        if not results:
            return None
        return {"lat": float(results[0]["lat"]), "lon": float(results[0]["lon"])}

    def _mock_places_for(self, city: str, category: str) -> List[PlaceInfo]:
        key = city.lower().split(",")[0].strip()
        items = MOCK_PLACES.get(
            key,
            [
                PlaceInfo(
                    name=f"{city} Heritage Center",
                    category="historical",
                    description=f"Curated sample historical landmark in {city}.",
                    outdoor=True,
                ),
                PlaceInfo(
                    name=f"{city} Central Botanical Park",
                    category="nature",
                    description=f"Curated sample public park in {city}.",
                    outdoor=True,
                ),
                PlaceInfo(
                    name=f"{city} City Museum",
                    category="museum",
                    description=f"Curated sample indoor museum in {city}.",
                    outdoor=False,
                ),
            ],
        )
        cat = category.lower().strip()
        if cat in ("", "all"):
            return items
        filtered = [p for p in items if cat in p.category.lower()]
        return filtered or items

    async def search_tourist_places(
        self, city: str, category: str = "all", limit: int = 6
    ) -> TouristPlacesResult:
        clean_city = normalize_city(city)
        clean_cat = (category or "all").strip().lower()
        try:
            coords = await self._geocode_osm(clean_city)
            if not coords:
                raise ValueError(f"Location not found in OpenStreetMap: {clean_city}")

            filters = CATEGORY_OSM_FILTERS.get(clean_cat, CATEGORY_OSM_FILTERS["all"])
            clauses = "\n  ".join(
                f'{f}(around:12000,{coords["lat"]},{coords["lon"]});' for f in filters
            )
            overpass_query = f"[out:json][timeout:10];(\n  {clauses}\n);out body {limit * 3};"
            payload = await self._request_json(
                "POST", OVERPASS_URL, data={"data": overpass_query}
            )
            places: List[PlaceInfo] = []
            seen: set[str] = set()
            for elem in payload.get("elements", []):
                tags = elem.get("tags") or {}
                name = tags.get("name")
                if not name or name.lower() in seen:
                    continue
                seen.add(name.lower())
                kind = (
                    tags.get("tourism")
                    or tags.get("historic")
                    or tags.get("leisure")
                    or tags.get("amenity")
                    or clean_cat
                )
                is_outdoor = kind not in ("museum", "restaurant", "cafe", "gallery")
                places.append(
                    PlaceInfo(
                        name=name,
                        category=str(kind),
                        description=tags.get("description")
                        or f"OpenStreetMap {kind.replace('_', ' ')} near {clean_city}.",
                        outdoor=is_outdoor,
                        latitude=elem.get("lat"),
                        longitude=elem.get("lon"),
                    )
                )
                if len(places) >= limit:
                    break

            if not places:
                raise ValueError("Overpass returned zero named POIs.")

            return TouristPlacesResult(
                city=clean_city,
                category=clean_cat,
                places=places,
                data_source="live",
                note="Live POI results from OpenStreetMap (Nominatim + Overpass API).",
            )
        except (httpx.HTTPError, ValueError) as exc:
            if not self.settings.allow_mock_fallback:
                raise RuntimeError(f"Travel POI lookup failed for {clean_city}: {exc}") from exc
            logger.warning("OSM lookup failed (%s); returning MOCK places.", exc)
            return TouristPlacesResult(
                city=clean_city,
                category=clean_cat,
                places=self._mock_places_for(clean_city, clean_cat)[:limit],
                data_source="mock",
                note=(
                    "MOCK DATA: OpenStreetMap was unavailable or returned no matches. "
                    "Do not treat as live listings."
                ),
            )

    async def get_travel_information(
        self, source: str, destination: str
    ) -> TravelRouteInfo:
        clean_src = normalize_city(source)
        clean_dst = normalize_city(destination)
        try:
            src_lat, src_lon, src_name = await self.weather_service.geocode_city(clean_src)
            dst_lat, dst_lon, dst_name = await self.weather_service.geocode_city(clean_dst)
            dist_km = haversine_km(src_lat, src_lon, dst_lat, dst_lon)
            data_source = "derived"
            note = (
                "Great-circle distance calculated from live Open-Meteo geocoding coordinates; "
                "drive time is an approximate estimate (1.25x road factor at 55 km/h)."
            )
        except (httpx.HTTPError, ValueError) as exc:
            if not self.settings.allow_mock_fallback:
                raise RuntimeError(f"Route lookup failed: {exc}") from exc
            logger.warning("Geocoding failed (%s); returning MOCK route estimate.", exc)
            src_name, dst_name = clean_src, clean_dst
            dist_km = 280.0
            data_source = "mock"
            note = "MOCK DATA: Geocoding unavailable; distance and drive time are placeholders."

        drive_hrs = estimate_drive_hours(dist_km)
        if dist_km < 60:
            modes = ["cab / car", "metro / local bus", "auto / rideshare"]
            tip = "Leave after morning rush hour (9:30–11:00 AM) to save travel time."
        elif dist_km < 400:
            modes = ["intercity car / cab", "express bus", "intercity train"]
            tip = "Start early (before 7:00 AM) to beat highway congestion and enjoy daylight."
        else:
            modes = ["flight", "overnight express train"]
            tip = "Flights save significant time; book train seats well in advance on weekends."

        return TravelRouteInfo(
            source=src_name,
            destination=dst_name,
            distance_km=dist_km,
            estimated_drive_hours=drive_hrs,
            suggested_modes=modes,
            best_departure_tip=tip,
            data_source=data_source,
            note=note,
        )

    async def estimate_trip_suitability(
        self, city: str, target_date: Optional[str] = "tomorrow"
    ) -> TripSuitabilityResult:
        clean_city = normalize_city(city)
        parsed = parse_target_date(target_date)
        forecast = await self.weather_service.get_weather_forecast(
            clean_city, target_date=parsed.isoformat()
        )
        places_res = await self.search_tourist_places(clean_city, category="all", limit=5)

        score = 100
        reasons: List[str] = []
        precautions: List[str] = []

        # Temperature scoring
        if forecast.temp_max_c >= 38:
            score -= 35
            reasons.append(f"Very high peak temperature ({forecast.temp_max_c}°C).")
            precautions.append("Stay hydrated and avoid noon-3 PM outdoor exposure.")
        elif forecast.temp_max_c >= 33:
            score -= 15
            reasons.append(f"Warm afternoon peak ({forecast.temp_max_c}°C).")
            precautions.append("Plan outdoor walks before 10 AM or after 4:30 PM.")
        elif forecast.temp_min_c <= 8:
            score -= 15
            reasons.append(f"Chilly morning low ({forecast.temp_min_c}°C).")
            precautions.append("Carry a warm layer for early morning and evening.")
        else:
            reasons.append(
                f"Comfortable temperature range ({forecast.temp_min_c}°C – {forecast.temp_max_c}°C)."
            )

        # Rain scoring
        if forecast.precipitation_probability_pct >= 70 or forecast.precipitation_mm >= 10:
            score -= 35
            reasons.append(
                f"High rain likelihood ({forecast.precipitation_probability_pct}%, "
                f"{forecast.precipitation_mm} mm)."
            )
            precautions.append("Carry rain gear and prioritize indoor attractions.")
        elif forecast.precipitation_probability_pct >= 40:
            score -= 15
            reasons.append(
                f"Moderate rain chance ({forecast.precipitation_probability_pct}%)."
            )
            precautions.append("Keep a compact umbrella and indoor backup plan.")
        else:
            reasons.append(
                f"Low precipitation probability ({forecast.precipitation_probability_pct}%)."
            )

        # Wind & storm scoring
        if "thunderstorm" in forecast.condition.lower():
            score -= 30
            reasons.append(f"Stormy weather forecast: {forecast.condition}.")
            precautions.append("Avoid open lakes, hilltops, and exposed trails during storms.")
        elif forecast.wind_speed_max_kmh >= 35:
            score -= 15
            reasons.append(f"Gusty winds up to {forecast.wind_speed_max_kmh} km/h.")
            precautions.append("Be cautious near waterfronts and elevated viewpoints.")

        # UV precaution
        if forecast.uv_index_max is not None and forecast.uv_index_max >= 8:
            precautions.append(f"High UV index ({forecast.uv_index_max}) — use SPF 30+ and a hat.")

        score = max(0, min(100, score))
        if score >= 80:
            suitability = "excellent"
        elif score >= 60:
            suitability = "good"
        elif score >= 40:
            suitability = "moderate"
        else:
            suitability = "poor"

        if suitability in ("excellent", "good"):
            recommended = [p.name for p in places_res.places if p.outdoor][:3]
        else:
            indoor = [p.name for p in places_res.places if not p.outdoor]
            recommended = indoor[:3] or [f"Indoor cafes, galleries, and museums in {clean_city}"]

        data_source = (
            "mock"
            if (forecast.data_source == "mock" or places_res.data_source == "mock")
            else "derived"
        )
        note = (
            f"Derived from weather ({forecast.data_source}) and places ({places_res.data_source})."
        )
        if data_source == "mock":
            note = f"CONTAINS MOCK DATA — {note}"

        return TripSuitabilityResult(
            city=clean_city,
            date=parsed.isoformat(),
            suitability=suitability,
            score_out_of_100=score,
            weather_summary=(
                f"{forecast.condition}, {forecast.temp_min_c}°C–{forecast.temp_max_c}°C, "
                f"{forecast.precipitation_probability_pct}% rain chance, "
                f"wind up to {forecast.wind_speed_max_kmh} km/h."
            ),
            reasons=reasons,
            recommended_activities=recommended,
            precautions=precautions,
            data_source=data_source,
            note=note,
        )
