"""Translates discovered MCP JSON Schemas into Gemini FunctionDeclarations.

Why this adapter exists:
MCP uses standard JSON Schema (including keys like `$schema`, `additionalProperties`,
`title`, `default`, and `anyOf: [{type: ...}, {type: "null"}]`).
Gemini's FunctionDeclaration schema expects a cleaner subset, so we sanitize schemas
recursively without hardcoding any tool definitions.
"""

from __future__ import annotations

from typing import Any, Dict, List

from mcp_client.registry import RegisteredTool

_ALLOWED_SCHEMA_KEYS = {"type", "description", "properties", "required", "items", "enum"}
_ALLOWED_TYPES = {"string", "number", "integer", "boolean", "array", "object"}


def sanitize_json_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize an MCP tool inputSchema into a Gemini-compatible JSON Schema dict."""
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}

    # Handle Pydantic Optional fields serialized as anyOf: [actual_type, {"type": "null"}]
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        non_null = [
            branch for branch in schema["anyOf"]
            if isinstance(branch, dict) and branch.get("type") != "null"
        ]
        if non_null:
            merged = dict(non_null[0])
            if "description" in schema and "description" not in merged:
                merged["description"] = schema["description"]
            return sanitize_json_schema(merged)

    cleaned: Dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _ALLOWED_SCHEMA_KEYS:
            continue
        if key == "type":
            if isinstance(value, str) and value.lower() in _ALLOWED_TYPES:
                cleaned["type"] = value.lower()
            elif isinstance(value, list):
                non_null_types = [t.lower() for t in value if isinstance(t, str) and t != "null"]
                cleaned["type"] = non_null_types[0] if non_null_types else "string"
        elif key == "properties" and isinstance(value, dict):
            cleaned["properties"] = {
                prop_name: sanitize_json_schema(prop_schema)
                for prop_name, prop_schema in value.items()
            }
        elif key == "items" and isinstance(value, dict):
            cleaned["items"] = sanitize_json_schema(value)
        elif key == "required" and isinstance(value, list):
            cleaned["required"] = [str(r) for r in value]
        elif key == "enum" and isinstance(value, list):
            cleaned["enum"] = value
        elif key == "description" and isinstance(value, str):
            cleaned["description"] = value

    cleaned.setdefault("type", "object")
    if cleaned["type"] == "object":
        cleaned.setdefault("properties", {})
        if "required" in cleaned:
            valid_props = set(cleaned["properties"].keys())
            filtered = [r for r in cleaned["required"] if r in valid_props]
            if filtered:
                cleaned["required"] = filtered
            else:
                cleaned.pop("required", None)

    return cleaned


def to_declaration_dict(tool: RegisteredTool) -> Dict[str, Any]:
    """Convert a RegisteredTool into a Gemini FunctionDeclaration-compatible dictionary."""
    return {
        "name": tool.namespaced_name,
        "description": tool.description,
        "parameters": sanitize_json_schema(tool.input_schema),
    }


def build_gemini_tools(registered_tools: List[RegisteredTool]) -> List[Any]:
    """Convert discovered MCP tools into a `google.genai.types.Tool` list."""
    if not registered_tools:
        return []

    from google.genai import types

    declarations = [
        types.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            parameters_json_schema=spec["parameters"],
        )
        for spec in (to_declaration_dict(t) for t in registered_tools)
    ]
    return [types.Tool(function_declarations=declarations)]
