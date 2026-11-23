"""The MCP server: tools Claude Desktop calls over streamable HTTP at /mcp."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from invstr.mcp.read_tools import register_read_tools
from invstr.mcp.write_tools import register_write_tools

INSTRUCTIONS = (
    "invstr is a paper-trading app (CAD/USD, daily signals). Everything here is paper money; "
    "nothing places real orders. Money values are decimal strings. Dates are ISO dates.")


def build_mcp(state, mode: str) -> MCPServer:
    """The server for `mode` ("read" or "write"); `state` is the FastAPI app state.

    Read tools are always registered. Write tools only in "write" mode."""
    if mode not in ("read", "write"):
        raise ValueError(f"MCP mode must be read or write, not {mode!r}")
    server = MCPServer("invstr", instructions=INSTRUCTIONS)
    register_read_tools(server, state)
    if mode == "write":
        register_write_tools(server, state)
    return server
