"""Shared validation and geometry helpers used by MCP servers."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Optional

_CITY_ALLOWED_RE = re.compile(r"^[a-zA-Z0-9\s,.\-']+$")


def normalize_city(city: str) -> str:
    """Trim, collapse whitespace, and validate a city name."""
    cleaned = " ".join((city or "").strip().split())
    if not cleaned:
        raise ValueError("City name must not be empty.")
    if len(cleaned) > 100:
        raise ValueError("City name must be 100 characters or fewer.")
    if not _CITY_ALLOWED_RE.match(cleaned):
        raise ValueError(f"City name contains unsupported characters: {city!r}")
    return cleaned


def parse_target_date(raw_date: Optional[str], default_today: Optional[date] = None) -> date:
    """Parse an ISO date string ('YYYY-MM-DD') or natural keyword ('today', 'tomorrow')."""
    today = default_today or date.today()
    if raw_date is None or not str(raw_date).strip():
        return today

    text = str(raw_date).strip().lower()
    if text == "today":
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    if text == "day after tomorrow":
        return today + timedelta(days=2)

    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(
            f"Invalid date {raw_date!r}. Use 'YYYY-MM-DD', 'today', or 'tomorrow'."
        ) from exc


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    earth_radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(earth_radius_km * c, 1)


def estimate_drive_hours(distance_km: float, avg_speed_kmh: float = 55.0) -> float:
    """Rough road travel time estimate (applies a 1.25x road-winding factor)."""
    road_km = distance_km * 1.25
    return round(road_km / avg_speed_kmh, 1)
