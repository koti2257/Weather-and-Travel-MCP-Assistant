"""Typed Pydantic schemas returned by the Weather MCP Server."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

DataSource = Literal["live", "derived", "mock"]


class CurrentWeather(BaseModel):
    city: str
    resolved_location: str
    latitude: float
    longitude: float
    temperature_c: float
    feels_like_c: float
    humidity_pct: int
    wind_speed_kmh: float
    condition: str
    is_day: bool
    observed_at: str
    data_source: DataSource
    note: Optional[str] = None


class WeatherForecast(BaseModel):
    city: str
    resolved_location: str
    date: str
    temp_min_c: float
    temp_max_c: float
    precipitation_probability_pct: int
    precipitation_mm: float
    wind_speed_max_kmh: float
    uv_index_max: Optional[float] = None
    condition: str
    data_source: DataSource
    note: Optional[str] = None


class WeatherAlert(BaseModel):
    severity: Literal["info", "advisory", "warning"]
    category: str
    headline: str
    recommendation: str


class WeatherAlertsResult(BaseModel):
    city: str
    resolved_location: str
    alerts: List[WeatherAlert] = Field(default_factory=list)
    data_source: DataSource
    note: Optional[str] = None
