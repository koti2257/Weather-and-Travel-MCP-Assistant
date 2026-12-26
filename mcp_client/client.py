"""Multi-server MCP client manager supporting STDIO and Streamable HTTP transports.

Responsibilities:
- Connect to N configured MCP servers (each with its own 1:1 ClientSession).
- Discover tools, resources, and prompts dynamically at runtime.
- Route tool invocations dynamically using ToolRegistry (no hardcoded tool logic).
- Enforce connection and tool-execution timeouts.
- Isolate per-server failures so one bad server does not crash the host.
- Cleanly close all transports/subprocesses via AsyncExitStack.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from config.settings import PROJECT_ROOT
from mcp_client.exceptions import (
    MCPConnectionError,
    MCPTimeoutError,
    MCPToolExecutionError,
)
from mcp_client.registry import RegisteredTool, ToolRegistry

logger = logging.getLogger(__name__)


@dataclass
class MCPServerConfig:
    """Declarative configuration for a single MCP server."""

    name: str
    transport: str = "stdio"  # "stdio" or "streamable_http"
    enabled: bool = True
    command: Optional[str] = None
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    url: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    description: str = ""


@dataclass
class ServerStatus:
    """Live connection status for one configured server."""

    name: str
    transport: str
    connected: bool
    tool_count: int = 0
    error: Optional[str] = None


def load_server_configs(config_path: Path) -> List[MCPServerConfig]:
    """Load declarative MCP server entries from JSON."""
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    servers_dict: Dict[str, Any] = raw.get("servers", {})
    configs: List[MCPServerConfig] = []
    for name, entry in servers_dict.items():
        if not entry.get("enabled", True):
            continue
        configs.append(
            MCPServerConfig(
                name=name,
                transport=entry.get("transport", "stdio"),
                enabled=True,
                command=entry.get("command"),
                args=list(entry.get("args", [])),
                env=dict(entry.get("env", {})),
                url=entry.get("url"),
                headers=dict(entry.get("headers", {})),
                description=entry.get("description", ""),
            )
        )
    return configs


def _extract_result_payload(call_result: Any) -> Any:
    """Convert an MCP CallToolResult (v1 or v2) into plain Python data (dict/list/str)."""
    structured = getattr(call_result, "structured_content", None)
    if structured is None:
        structured = getattr(call_result, "structuredContent", None)
    if structured is not None:
        return structured

    content_items = getattr(call_result, "content", None) or []
    texts: List[str] = []
    for item in content_items:
        text = getattr(item, "text", None)
        if text is not None:
            texts.append(text)
        elif hasattr(item, "model_dump"):
            texts.append(json.dumps(item.model_dump()))
        else:
            texts.append(str(item))

    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except (ValueError, TypeError):
            return texts[0]
    if texts:
        return texts
    return {"message": "Tool returned empty content."}


class MultiServerMCPClient:
    """Manages multiple 1:1 MCP ClientSessions behind one unified interface."""

    def __init__(
        self,
        server_configs: List[MCPServerConfig],
        *,
        connect_timeout: float = 15.0,
        tool_timeout: float = 20.0,
    ) -> None:
        self.server_configs = server_configs
        self.connect_timeout = connect_timeout
        self.tool_timeout = tool_timeout

        self._exit_stack: Optional[AsyncExitStack] = None
        self._sessions: Dict[str, Any] = {}
        self._statuses: Dict[str, ServerStatus] = {}
        self.registry = ToolRegistry()

    @classmethod
    def from_config_file(
        cls,
        config_path: Path,
        *,
        connect_timeout: float = 15.0,
        tool_timeout: float = 20.0,
    ) -> "MultiServerMCPClient":
        return cls(
            load_server_configs(config_path),
            connect_timeout=connect_timeout,
            tool_timeout=tool_timeout,
        )

    async def connect_all(self) -> Dict[str, ServerStatus]:
        """Connect to all enabled MCP servers and discover their tools."""
        if self._exit_stack is not None:
            await self.close()

        self._exit_stack = AsyncExitStack()
        self.registry.clear()
        self._sessions.clear()
        self._statuses.clear()

        for cfg in self.server_configs:
            try:
                # Enter transport & session in the caller's task so anyio cancel scopes
                # exit in the same task during close(). Only wrap initialize/discovery in wait_for.
                await self._connect_single(cfg)
            except asyncio.TimeoutError:
                msg = f"Timed out connecting to '{cfg.name}' after {self.connect_timeout}s"
                logger.error(msg)
                self._statuses[cfg.name] = ServerStatus(
                    name=cfg.name, transport=cfg.transport, connected=False, error=msg
                )
            except Exception as exc:
                msg = f"Failed to connect to '{cfg.name}': {exc}"
                logger.error(msg)
                self._statuses[cfg.name] = ServerStatus(
                    name=cfg.name, transport=cfg.transport, connected=False, error=msg
                )

        return dict(self._statuses)

    async def _connect_single(self, cfg: MCPServerConfig) -> None:
        assert self._exit_stack is not None

        if cfg.transport == "stdio":
            command = sys.executable if cfg.command in (None, "${PYTHON}") else cfg.command
            env = dict(os.environ)
            env.update(cfg.env)
            # Ensure project root is importable for `python -m mcp_servers...`
            existing_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                f"{PROJECT_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(PROJECT_ROOT)
            )
            params = StdioServerParameters(
                command=command,
                args=cfg.args,
                env=env,
            )
            read_stream, write_stream = await self._exit_stack.enter_async_context(
                stdio_client(params)
            )
        elif cfg.transport == "streamable_http":
            if not cfg.url:
                raise MCPConnectionError(
                    f"Server '{cfg.name}' uses streamable_http but has no 'url' configured."
                )
            # Import lazily so environments without HTTP transport extras still work cleanly.
            from mcp.client.streamable_http import streamablehttp_client

            read_stream, write_stream, _ = await self._exit_stack.enter_async_context(
                streamablehttp_client(cfg.url, headers=cfg.headers or None)
            )
        else:
            raise MCPConnectionError(
                f"Unsupported MCP transport {cfg.transport!r} for server '{cfg.name}'."
            )

        session = await self._exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await asyncio.wait_for(session.initialize(), timeout=self.connect_timeout)
        self._sessions[cfg.name] = session

        tool_count = await self.discover_server_tools(cfg.name)
        self._statuses[cfg.name] = ServerStatus(
            name=cfg.name,
            transport=cfg.transport,
            connected=True,
            tool_count=tool_count,
        )
        logger.info("Connected to MCP server '%s' (%d tools).", cfg.name, tool_count)

    async def discover_server_tools(self, server_name: str) -> int:
        """Query a connected server via `tools/list` and register its tools dynamically."""
        session = self._sessions.get(server_name)
        if session is None:
            raise MCPConnectionError(f"Server '{server_name}' is not connected.")

        self.registry.remove_server(server_name)
        result = await asyncio.wait_for(session.list_tools(), timeout=self.tool_timeout)
        tools = getattr(result, "tools", [])
        for tool in tools:
            schema = (
                getattr(tool, "input_schema", None)
                or getattr(tool, "inputSchema", None)
                or {"type": "object", "properties": {}}
            )
            self.registry.register(
                server_name=server_name,
                original_name=tool.name,
                description=getattr(tool, "description", "") or "",
                input_schema=schema,
            )
        return len(tools)

    def get_discovered_tools(self) -> List[RegisteredTool]:
        return self.registry.all_tools()

    def get_statuses(self) -> List[ServerStatus]:
        return list(self._statuses.values())

    async def call_tool(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        *,
        timeout: Optional[float] = None,
    ) -> Any:
        """Invoke a discovered MCP tool dynamically by namespaced or unique original name."""
        registered = self.registry.resolve(tool_name)
        session = self._sessions.get(registered.server_name)
        if session is None:
            raise MCPConnectionError(
                f"Server '{registered.server_name}' is no longer connected."
            )

        effective_timeout = timeout if timeout is not None else self.tool_timeout
        try:
            result = await asyncio.wait_for(
                session.call_tool(registered.original_name, arguments or {}),
                timeout=effective_timeout,
            )
        except asyncio.TimeoutError as exc:
            raise MCPTimeoutError(
                f"Tool '{registered.namespaced_name}' timed out after {effective_timeout}s."
            ) from exc
        except Exception as exc:
            raise MCPToolExecutionError(
                f"Tool '{registered.namespaced_name}' failed: {exc}"
            ) from exc

        payload = _extract_result_payload(result)
        is_error = bool(
            getattr(result, "is_error", False) or getattr(result, "isError", False)
        )
        if is_error:
            raise MCPToolExecutionError(
                f"Server '{registered.server_name}' reported error for "
                f"'{registered.original_name}': {payload}"
            )
        return payload

    async def list_resources(self) -> List[Dict[str, Any]]:
        """Discover MCP resources across all connected servers."""
        resources: List[Dict[str, Any]] = []
        for server_name, session in self._sessions.items():
            try:
                res = await asyncio.wait_for(
                    session.list_resources(), timeout=self.tool_timeout
                )
                for item in getattr(res, "resources", []):
                    resources.append(
                        {
                            "server_name": server_name,
                            "uri": str(item.uri),
                            "name": getattr(item, "name", str(item.uri)),
                            "description": getattr(item, "description", "") or "",
                        }
                    )
            except Exception as exc:
                logger.warning("Failed listing resources on '%s': %s", server_name, exc)
        return resources

    async def read_resource(self, server_name: str, uri: str) -> Any:
        """Read a specific resource URI from a connected MCP server."""
        session = self._sessions.get(server_name)
        if session is None:
            raise MCPConnectionError(f"Server '{server_name}' is not connected.")
        res = await asyncio.wait_for(
            session.read_resource(uri), timeout=self.tool_timeout
        )
        return [
            getattr(c, "text", str(c)) for c in getattr(res, "contents", [])
        ]

    async def list_prompts(self) -> List[Dict[str, Any]]:
        """Discover MCP prompt templates across all connected servers."""
        prompts: List[Dict[str, Any]] = []
        for server_name, session in self._sessions.items():
            try:
                res = await asyncio.wait_for(
                    session.list_prompts(), timeout=self.tool_timeout
                )
                for item in getattr(res, "prompts", []):
                    prompts.append(
                        {
                            "server_name": server_name,
                            "name": item.name,
                            "description": getattr(item, "description", "") or "",
                        }
                    )
            except Exception as exc:
                logger.warning("Failed listing prompts on '%s': %s", server_name, exc)
        return prompts

    async def get_prompt(
        self, server_name: str, prompt_name: str, arguments: Optional[Dict[str, str]] = None
    ) -> List[Dict[str, Any]]:
        """Retrieve a rendered prompt template from a connected MCP server."""
        session = self._sessions.get(server_name)
        if session is None:
            raise MCPConnectionError(f"Server '{server_name}' is not connected.")
        res = await asyncio.wait_for(
            session.get_prompt(prompt_name, arguments or {}),
            timeout=self.tool_timeout,
        )
        messages: List[Dict[str, Any]] = []
        for msg in getattr(res, "messages", []):
            content = getattr(msg, "content", None)
            text = getattr(content, "text", str(content))
            messages.append({"role": getattr(msg, "role", "user"), "text": text})
        return messages

    async def close(self) -> None:
        """Close all active MCP client sessions and subprocesses cleanly."""
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception as exc:
                logger.warning("Error while closing MCP sessions: %s", exc)
            finally:
                self._exit_stack = None
        self._sessions.clear()
        self.registry.clear()
        for name, status in list(self._statuses.items()):
            self._statuses[name] = ServerStatus(
                name=name,
                transport=status.transport,
                connected=False,
                tool_count=0,
                error=status.error,
            )

    async def __aenter__(self) -> "MultiServerMCPClient":
        await self.connect_all()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.close()
