"""Custom exceptions for MCP connection, discovery, and tool execution."""

from __future__ import annotations


class MCPError(Exception):
    """Base error for MCP client operations."""


class MCPConnectionError(MCPError):
    """Raised when connecting to an MCP server fails."""


class MCPTimeoutError(MCPError):
    """Raised when a connection or tool invocation exceeds its timeout."""


class MCPToolNotFoundError(MCPError):
    """Raised when the requested tool is not registered on any connected server."""


class MCPToolExecutionError(MCPError):
    """Raised when an MCP server reports an error while executing a tool."""
