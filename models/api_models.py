"""Pydantic schemas for FastAPI endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """Input payload for POST /api/v1/chat."""

    query: str = Field(
        ...,
        min_length=2,
        max_length=1000,
        description="Natural-language weather or travel question.",
        examples=[
            "Check the weather in Hyderabad tomorrow and suggest whether it is suitable for an outdoor trip."
        ],
    )
    max_iterations: Optional[int] = Field(
        default=None,
        ge=1,
        le=15,
        description="Optional override for the agent's max ReAct iterations.",
    )


class AgentStep(BaseModel):
    """Single observed step in the agent's ReAct execution trace."""

    iteration: int
    action: Literal["tool_call", "final_answer", "max_iterations_reached", "error"]
    tool_name: Optional[str] = None
    tool_args: Optional[Dict[str, Any]] = None
    observation_preview: Optional[str] = None
    is_error: bool = False


class ChatResponse(BaseModel):
    """Structured response returned by POST /api/v1/chat."""

    query: str
    answer: str
    tools_used: List[str] = Field(default_factory=list)
    iterations: int
    trace: List[AgentStep] = Field(default_factory=list)


class ToolSummary(BaseModel):
    """Discovered MCP tool metadata exposed by GET /api/v1/tools."""

    namespaced_name: str
    original_name: str
    server_name: str
    description: str
    input_schema: Dict[str, Any]


class DirectToolCallRequest(BaseModel):
    """Payload for POST /api/v1/tools/call (direct MCP debugging from UI)."""

    tool_name: str = Field(..., min_length=1)
    arguments: Dict[str, Any] = Field(default_factory=dict)


class ResourceReadRequest(BaseModel):
    """Payload for POST /api/v1/resources/read."""

    server_name: str = Field(..., min_length=1)
    uri: str = Field(..., min_length=1)


class PromptGetRequest(BaseModel):
    """Payload for POST /api/v1/prompts/get."""

    server_name: str = Field(..., min_length=1)
    prompt_name: str = Field(..., min_length=1)
    arguments: Dict[str, str] = Field(default_factory=dict)


class ServerHealth(BaseModel):
    """Connection status for a single configured MCP server."""

    name: str
    transport: str
    connected: bool
    tool_count: int = 0
    error: Optional[str] = None


class HealthResponse(BaseModel):
    """Overall service health summary."""

    status: Literal["ok", "degraded"]
    app_name: str
    gemini_configured: bool
    servers: List[ServerHealth]
