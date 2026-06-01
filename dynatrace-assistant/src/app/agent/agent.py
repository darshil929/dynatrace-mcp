"""Assembly of the root LlmAgent: Gemini 2.5 Flash with the Dynatrace MCP toolset."""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.tools.base_tool import BaseTool

from app.agent.tools.mcp_toolset import build_mcp_toolset
from app.config import get_settings
from app.services.mcp_client import RateLimiter

ToolCallback = Callable[
    [BaseTool, dict[str, Any], Context],
    Awaitable[dict[str, Any] | None],
]

_PROMPT_PATH = Path(__file__).parent / "prompts" / "system_prompt.md"


def load_system_prompt() -> str:
    """Load the versioned system prompt that defines tool doctrine and provenance rules."""
    return _PROMPT_PATH.read_text(encoding="utf-8")


def make_throttle_callback(limiter: RateLimiter) -> ToolCallback:
    """Build a before_tool_callback that throttles every MCP tool call through the limiter.

    Returning None lets the tool call proceed once a rate-limit slot has been acquired.
    """

    async def throttle(
        tool: BaseTool,
        args: dict[str, Any],
        tool_context: Context,
    ) -> dict[str, Any] | None:
        await limiter.acquire()
        return None

    return throttle


def build_agent(model: str, mcp_base_url: str) -> LlmAgent:
    """Assemble the root agent with the MCP toolset, system instruction, and rate-limit guard.

    This single entrypoint is used by the adk web dev UI now and by the FastAPI runner later.
    """
    settings = get_settings()
    limiter = RateLimiter(
        max_calls=settings.mcp_rate_limit_max_calls,
        window_seconds=settings.mcp_rate_limit_window_seconds,
    )
    return LlmAgent(
        model=model,
        name="dynatrace_assistant",
        description="SRE observability assistant for the Dynatrace Managed environment.",
        instruction=load_system_prompt(),
        tools=[build_mcp_toolset(mcp_base_url)],
        before_tool_callback=make_throttle_callback(limiter),
    )


_settings = get_settings()
root_agent = build_agent(_settings.gemini_model, _settings.mcp_base_url)
