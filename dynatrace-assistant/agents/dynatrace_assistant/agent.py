"""ADK discovery shim that re-exports the agent implemented in the app package."""

from app.agent.agent import root_agent

__all__ = ["root_agent"]
