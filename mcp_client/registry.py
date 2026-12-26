"""Dynamic registry mapping discovered MCP tools to their owning server."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from mcp_client.exceptions import MCPToolNotFoundError


@dataclass(frozen=True)
class RegisteredTool:
    """Metadata for a single tool discovered from a connected MCP server."""

    namespaced_name: str
    original_name: str
    server_name: str
    description: str
    input_schema: Dict[str, Any] = field(default_factory=dict)
class ToolRegistry:
    """Stores tools discovered at runtime across multiple MCP servers.

    Namespacing (`<server>__<tool>`) prevents collisions if two servers happen
    to expose a tool with the same name.
    """

    def __init__(self) -> None:
        self._by_namespaced: Dict[str, RegisteredTool] = {}

    @staticmethod
    def make_namespaced_name(server_name: str, tool_name: str) -> str:
        safe_server = server_name.strip().replace("-", "_")
        safe_tool = tool_name.strip().replace("-", "_")
        return f"{safe_server}__{safe_tool}"

    def register(
        self,
        *,
        server_name: str,
        original_name: str,
        description: str,
        input_schema: Optional[Dict[str, Any]] = None,
    ) -> RegisteredTool:
        namespaced = self.make_namespaced_name(server_name, original_name)
        entry = RegisteredTool(
            namespaced_name=namespaced,
            original_name=original_name,
            server_name=server_name,
            description=(description or f"Tool {original_name} from {server_name}").strip(),
            input_schema=input_schema or {"type": "object", "properties": {}},
        )
        self._by_namespaced[namespaced] = entry
        return entry

    def remove_server(self, server_name: str) -> None:
        to_delete = [
            key for key, tool in self._by_namespaced.items() if tool.server_name == server_name
        ]
        for key in to_delete:
            del self._by_namespaced[key]

    def clear(self) -> None:
        self._by_namespaced.clear()

    def all_tools(self) -> List[RegisteredTool]:
        return list(self._by_namespaced.values())

    def count_for_server(self, server_name: str) -> int:
        return sum(1 for t in self._by_namespaced.values() if t.server_name == server_name)

    def resolve(self, name: str) -> RegisteredTool:
        """Look up a tool by namespaced name (or unique original name)."""
        if name in self._by_namespaced:
            return self._by_namespaced[name]

        matches = [t for t in self._by_namespaced.values() if t.original_name == name]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            options = ", ".join(m.namespaced_name for m in matches)
            raise MCPToolNotFoundError(
                f"Ambiguous tool name {name!r}. Use a namespaced name: {options}"
            )
        raise MCPToolNotFoundError(f"Tool {name!r} was not found in any connected MCP server.")
