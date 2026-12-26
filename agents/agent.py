"""Gemini-powered AI Agent with a controlled ReAct tool-calling loop.

Key design principles:
- Zero hardcoded tool names or execution branches.
- Tools are discovered dynamically from MultiServerMCPClient at runtime.
- Strict iteration limit prevents runaway loops and excessive API usage.
- Full execution trace records every tool call and observation for debugging/learning.
- Supports injecting a custom `llm_callable` so tests run deterministically offline.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from agents.prompts import build_system_prompt
from agents.tool_adapter import build_gemini_tools, to_declaration_dict
from mcp_client.client import MultiServerMCPClient
from mcp_client.exceptions import MCPError
from models.api_models import AgentStep, ChatResponse

logger = logging.getLogger(__name__)


@dataclass
class LLMToolCall:
    """Normalized representation of one tool call requested by the LLM."""

    name: str
    arguments: Dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMTurnResult:
    """Normalized single-turn output from the LLM (text and/or tool calls)."""

    text: Optional[str] = None
    tool_calls: List[LLMToolCall] = field(default_factory=list)
    raw_content: Any = None


LLMCaller = Callable[
    [List[Any], List[Dict[str, Any]], str],
    Awaitable[LLMTurnResult],
]


def _truncate_preview(payload: Any, max_len: int = 300) -> str:
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    return text if len(text) <= max_len else f"{text[:max_len]}..."


class WeatherTravelAgent:
    """Controlled ReAct agent bridging Gemini and MultiServerMCPClient."""

    def __init__(
        self,
        mcp_client: MultiServerMCPClient,
        *,
        gemini_api_key: str = "",
        model_name: str = "gemini-3.5-flash-lite",
        max_iterations: int = 6,
        llm_caller: Optional[LLMCaller] = None,
    ) -> None:
        self.mcp_client = mcp_client
        self.gemini_api_key = gemini_api_key
        self.model_name = model_name
        self.max_iterations = max_iterations
        self._custom_llm_caller = llm_caller
        self._genai_client: Any = None

    @property
    def is_configured(self) -> bool:
        return bool(self._custom_llm_caller or self.gemini_api_key.strip())

    def _ensure_genai_client(self) -> Any:
        if self._genai_client is None:
            if not self.gemini_api_key.strip():
                raise RuntimeError(
                    "GEMINI_API_KEY is not configured. Copy .env.example to .env and add your key."
                )
            from google import genai

            self._genai_client = genai.Client(api_key=self.gemini_api_key.strip())
        return self._genai_client

    async def _call_gemini(
        self,
        contents: List[Any],
        system_prompt: str,
        gemini_tools: List[Any],
    ) -> LLMTurnResult:
        from google.genai import types

        client = self._ensure_genai_client()
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=gemini_tools or None,
            temperature=0.2,
            # Disable SDK auto-execution so OUR ReAct controller handles MCP routing & tracing.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        response = await client.aio.models.generate_content(
            model=self.model_name,
            contents=contents,
            config=config,
        )

        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return LLMTurnResult(text="The model returned an empty response.")

        content = candidates[0].content
        parts = getattr(content, "parts", None) or []
        tool_calls: List[LLMToolCall] = []
        text_chunks: List[str] = []

        for part in parts:
            fc = getattr(part, "function_call", None)
            if fc is not None and getattr(fc, "name", None):
                args = dict(fc.args) if getattr(fc, "args", None) else {}
                tool_calls.append(LLMToolCall(name=fc.name, arguments=args))
            elif getattr(part, "text", None):
                text_chunks.append(part.text)

        return LLMTurnResult(
            text="\n".join(text_chunks).strip() or None,
            tool_calls=tool_calls,
            raw_content=content,
        )

    async def run(
        self,
        user_query: str,
        *,
        max_iterations: Optional[int] = None,
    ) -> ChatResponse:
        """Execute the ReAct loop: Think -> Act (MCP tool) -> Observe -> Final Answer."""
        limit = max_iterations or self.max_iterations
        system_prompt = build_system_prompt()
        discovered_tools = self.mcp_client.get_discovered_tools()
        tool_dicts = [to_declaration_dict(t) for t in discovered_tools]
        gemini_tools = [] if self._custom_llm_caller else build_gemini_tools(discovered_tools)

        trace: List[AgentStep] = []
        tools_used: List[str] = []

        # Build conversation history (native Content objects for Gemini, dicts for custom mock caller).
        if self._custom_llm_caller is not None:
            contents: List[Any] = [{"role": "user", "text": user_query}]
        else:
            from google.genai import types

            contents = [types.Content(role="user", parts=[types.Part.from_text(text=user_query)])]

        for iteration in range(1, limit + 1):
            if self._custom_llm_caller is not None:
                turn = await self._custom_llm_caller(contents, tool_dicts, system_prompt)
            else:
                turn = await self._call_gemini(contents, system_prompt, gemini_tools)

            # No tool call requested -> the model has produced its final answer.
            if not turn.tool_calls:
                final_text = turn.text or "I could not generate a response for this request."
                trace.append(
                    AgentStep(
                        iteration=iteration,
                        action="final_answer",
                        observation_preview=_truncate_preview(final_text),
                    )
                )
                return ChatResponse(
                    query=user_query,
                    answer=final_text,
                    tools_used=tools_used,
                    iterations=iteration,
                    trace=trace,
                )

            # Record the model's tool-call turn into history before appending observations.
            if self._custom_llm_caller is not None:
                contents.append(
                    {
                        "role": "model",
                        "tool_calls": [
                            {"name": tc.name, "args": tc.arguments} for tc in turn.tool_calls
                        ],
                    }
                )
            elif turn.raw_content is not None:
                contents.append(turn.raw_content)

            # Execute every requested MCP tool dynamically and collect observations.
            response_parts: List[Any] = []
            for tc in turn.tool_calls:
                tools_used.append(tc.name)
                try:
                    result = await self.mcp_client.call_tool(tc.name, tc.arguments)
                    is_error = False
                    response_payload = (
                        result if isinstance(result, dict) else {"result": result}
                    )
                except MCPError as exc:
                    is_error = True
                    response_payload = {"error": str(exc)}
                    logger.warning("MCP tool error for '%s': %s", tc.name, exc)
                except Exception as exc:
                    is_error = True
                    response_payload = {"error": f"Unexpected tool execution error: {exc}"}
                    logger.exception("Unexpected error running tool '%s'", tc.name)

                trace.append(
                    AgentStep(
                        iteration=iteration,
                        action="error" if is_error else "tool_call",
                        tool_name=tc.name,
                        tool_args=tc.arguments,
                        observation_preview=_truncate_preview(response_payload),
                        is_error=is_error,
                    )
                )

                if self._custom_llm_caller is not None:
                    response_parts.append(
                        {"name": tc.name, "response": response_payload, "is_error": is_error}
                    )
                else:
                    from google.genai import types

                    response_parts.append(
                        types.Part.from_function_response(
                            name=tc.name,
                            response=response_payload,
                        )
                    )

            # Append tool observations back to the conversation for the next reasoning turn.
            if self._custom_llm_caller is not None:
                contents.append({"role": "tool", "responses": response_parts})
            else:
                from google.genai import types

                contents.append(types.Content(role="user", parts=response_parts))

        # Safety stop if the model keeps calling tools past max_iterations.
        msg = (
            f"Stopped after reaching the maximum iteration limit ({limit}). "
            "Try narrowing your question."
        )
        trace.append(
            AgentStep(
                iteration=limit,
                action="max_iterations_reached",
                observation_preview=msg,
                is_error=True,
            )
        )
        return ChatResponse(
            query=user_query,
            answer=msg,
            tools_used=tools_used,
            iterations=limit,
            trace=trace,
        )
