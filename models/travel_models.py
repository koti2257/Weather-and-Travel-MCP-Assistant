"""Typed Pydantic schemas returned by the Travel MCP Server."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

DataSource = Literal["live", "derived", "mock"]


class PlaceInfo(BaseModel):
    name: str
    category: str
    description: str
    outdoor: bool = True
    latitude: Optional[float] = None
    longitude: Optional[float] = None


class TouristPlacesResult(BaseModel):
    city: str
    category: str = "all"
    places: List[PlaceInfo] = Field(default_factory=list)
    data_source: DataSource
    note: Optional[str] = None


class TravelRouteInfo(BaseModel):
    source: str
    destination: str
    distance_km: float
    estimated_drive_hours: float
    suggested_modes: List[str] = Field(default_factory=list)
    best_departure_tip: str
    data_source: DataSource
    note: Optional[str] = None


class TripSuitabilityResult(BaseModel):
    city: str
    date: str
    suitability: Literal["excellent", "good", "moderate", "poor"]
    score_out_of_100: int = Field(ge=0, le=100)
    weather_summary: str
    reasons: List[str] = Field(default_factory=list)
    recommended_activities: List[str] = Field(default_factory=list)
    precautions: List[str] = Field(default_factory=list)
    data_source: DataSource
    note: Optional[str] = None
