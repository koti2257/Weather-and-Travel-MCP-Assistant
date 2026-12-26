"""Unit tests for MCP JSON Schema -> Gemini FunctionDeclaration adapter."""

from __future__ import annotations

from agents.tool_adapter import sanitize_json_schema, to_declaration_dict
from mcp_client.registry import RegisteredTool


def test_sanitize_json_schema_strips_unsupported_keys_and_unwraps_anyof() -> None:
    mcp_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "ForecastArgs",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "city": {"type": "string", "title": "City", "description": "City name"},
            "date": {
                "anyOf": [{"type": "string"}, {"type": "null"}],
                "default": "tomorrow",
                "description": "Target date",
            },
        },
        "required": ["city", "nonexistent_field"],
    }
    cleaned = sanitize_json_schema(mcp_schema)

    assert "$schema" not in cleaned
    assert "additionalProperties" not in cleaned
    assert "title" not in cleaned
    assert cleaned["required"] == ["city"]
    assert cleaned["properties"]["date"] == {
        "type": "string",
        "description": "Target date",
    }


def test_to_declaration_dict_preserves_namespaced_name() -> None:
    tool = RegisteredTool(
        namespaced_name="weather__get_weather_forecast",
        original_name="get_weather_forecast",
        server_name="weather",
        description="Get daily weather forecast.",
        input_schema={"type": "object", "properties": {"city": {"type": "string"}}},
    )
    decl = to_declaration_dict(tool)
    assert decl["name"] == "weather__get_weather_forecast"
    assert decl["parameters"]["properties"]["city"]["type"] == "string"
