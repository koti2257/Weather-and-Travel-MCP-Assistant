"""FastAPI routes exposing health checks, MCP inspection endpoints, and /chat."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Request

from agents.agent import WeatherTravelAgent
from mcp_client.client import MultiServerMCPClient
from mcp_client.exceptions import MCPError, MCPTimeoutError, MCPToolNotFoundError
from models.api_models import (
    ChatRequest,
    ChatResponse,
    DirectToolCallRequest,
    HealthResponse,
    PromptGetRequest,
    ResourceReadRequest,
    ServerHealth,
    ToolSummary,
)

router = APIRouter(prefix="/api/v1", tags=["assistant"])


def _get_mcp_client(request: Request) -> MultiServerMCPClient:
    return request.app.state.mcp_client


def _get_agent(request: Request) -> WeatherTravelAgent:
    return request.app.state.agent


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    """Report FastAPI health, Gemini configuration status, and MCP server connections."""
    client = _get_mcp_client(request)
    agent = _get_agent(request)
    statuses = [
        ServerHealth(
            name=s.name,
            transport=s.transport,
            connected=s.connected,
            tool_count=s.tool_count,
            error=s.error,
        )
        for s in client.get_statuses()
    ]
    all_connected = bool(statuses) and all(s.connected for s in statuses)
    return HealthResponse(
        status="ok" if all_connected else "degraded",
        app_name=request.app.state.settings.app_name,
        gemini_configured=agent.is_configured,
        servers=statuses,
    )


@router.get("/tools", response_model=List[ToolSummary])
async def list_tools(request: Request) -> List[ToolSummary]:
    """List all tools dynamically discovered across connected MCP servers."""
    client = _get_mcp_client(request)
    return [
        ToolSummary(
            namespaced_name=t.namespaced_name,
            original_name=t.original_name,
            server_name=t.server_name,
            description=t.description,
            input_schema=t.input_schema,
        )
        for t in client.get_discovered_tools()
    ]


@router.post("/tools/call")
async def call_tool_directly(payload: DirectToolCallRequest, request: Request) -> Dict[str, Any]:
    """Invoke any discovered MCP tool directly (useful for testing without Gemini)."""
    client = _get_mcp_client(request)
    try:
        result = await client.call_tool(payload.tool_name, payload.arguments)
        return {"tool_name": payload.tool_name, "arguments": payload.arguments, "result": result}
    except MCPToolNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MCPTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except MCPError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/resources")
async def list_resources(request: Request) -> List[Dict[str, Any]]:
    """List MCP resources exposed by all connected servers."""
    return await _get_mcp_client(request).list_resources()


@router.post("/resources/read")
async def read_resource(payload: ResourceReadRequest, request: Request) -> Dict[str, Any]:
    """Read an MCP resource URI directly from the owning server."""
    client = _get_mcp_client(request)
    try:
        contents = await client.read_resource(payload.server_name, payload.uri)
        return {"server_name": payload.server_name, "uri": payload.uri, "contents": contents}
    except MCPError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read resource: {exc}") from exc


@router.get("/prompts")
async def list_prompts(request: Request) -> List[Dict[str, Any]]:
    """List MCP prompt templates exposed by all connected servers."""
    return await _get_mcp_client(request).list_prompts()


@router.post("/prompts/get")
async def get_prompt(payload: PromptGetRequest, request: Request) -> Dict[str, Any]:
    """Retrieve a rendered MCP prompt template from the owning server."""
    client = _get_mcp_client(request)
    try:
        messages = await client.get_prompt(
            payload.server_name, payload.prompt_name, payload.arguments
        )
        return {
            "server_name": payload.server_name,
            "prompt_name": payload.prompt_name,
            "messages": messages,
        }
    except MCPError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to get prompt: {exc}") from exc


@router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """Send a natural-language question to the Gemini + MCP ReAct agent."""
    agent = _get_agent(request)
    if not agent.is_configured:
        raise HTTPException(
            status_code=503,
            detail=(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env, "
                "set GEMINI_API_KEY, and restart the server."
            ),
        )
    try:
        return await agent.run(payload.query, max_iterations=payload.max_iterations)
    except MCPError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {exc}") from exc
