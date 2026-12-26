"""Unit tests for shared validator and distance helpers."""

from __future__ import annotations

from datetime import date

import pytest

from tools.validators import (
    estimate_drive_hours,
    haversine_km,
    normalize_city,
    parse_target_date,
)


def test_normalize_city_cleans_whitespace() -> None:
    assert normalize_city("  Hyderabad   Telangana ") == "Hyderabad Telangana"


@pytest.mark.parametrize("bad_city", ["", "   ", "Hyder@bad!", "A" * 101])
def test_normalize_city_rejects_invalid_inputs(bad_city: str) -> None:
    with pytest.raises(ValueError):
        normalize_city(bad_city)


def test_parse_target_date_keywords_and_iso() -> None:
    base = date(2026, 12, 26)
    assert parse_target_date("today", default_today=base) == date(2026, 12, 26)
    assert parse_target_date("tomorrow", default_today=base) == date(2026, 12, 27)
    assert parse_target_date("2026-12-30", default_today=base) == date(2026, 12, 30)


def test_parse_target_date_invalid_format() -> None:
    with pytest.raises(ValueError):
        parse_target_date("26/12/2026")


def test_haversine_hyderabad_to_bengaluru() -> None:
    dist = haversine_km(17.385, 78.4867, 12.9716, 77.5946)
    assert 490 <= dist <= 515
    assert estimate_drive_hours(dist) > 10.0
