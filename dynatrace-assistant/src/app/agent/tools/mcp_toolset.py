"""Construction of the Dynatrace MCP toolset for the agent."""

from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams


def build_mcp_toolset(base_url: str) -> McpToolset:
    """Build the ADK McpToolset bound to the Dynatrace MCP server over streamable HTTP.

    The base_url points at the MCP endpoint exposed by the server in --http mode; the toolset
    discovers the server's tools and exposes them to the agent as native function calls.
    """
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(url=base_url),
    )
