"""The MCP server: tools Claude Desktop calls over streamable HTTP at /mcp."""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS
from pydantic import Field

from invstr.mcp.common import today, with_session
from invstr.mcp.read_tools import register_read_tools
from invstr.mcp.write_tools import register_write_tools

INSTRUCTIONS = (
    "invstr is a paper-trading app (CAD/USD, daily signals). Everything here is paper money; "
    "nothing places real orders. Money values are decimal strings. Dates are ISO dates.")


Account = Annotated[str | None, Field(
    description="Account name or number; leave blank for your first investing account")]
Ticker = Annotated[str, Field(
    description="Ticker of a stock invstr tracks, e.g. AAPL or SHOP (no exchange suffix)")]


def _prompt_text(state, fn) -> str:
    """The prompt text from `fn(session)`. The SDK hides every error but an MCPError behind
    "Error rendering prompt", so a bad account or ticker becomes an MCPError with its message."""
    try:
        return with_session(state, fn, commit=False)
    except ToolError as e:
        raise MCPError(INVALID_PARAMS, str(e)) from e


def register_prompts(server: MCPServer, state) -> None:
    """Prompts for Claude Desktop's "+" menu, each filled with live invstr data."""
    from invstr.services import research

    @server.prompt(name="morning_research", title="Morning research",
                   description="Research today's scan picks, buy signals and holdings of an "
                               "account, then save notes.")
    def morning_research(account: Account = None) -> str:
        return _prompt_text(state, lambda s: research.prompt_morning(
            s, research.resolve_account(s, account), today(state), state.clock()))

    @server.prompt(name="research_a_stock", title="Research a stock",
                   description="Research one stock in depth (your holding and plan of it, if "
                               "any), then save a note.")
    def research_a_stock(ticker: Ticker, account: Account = None) -> str:
        return _prompt_text(state, lambda s: research.stock_prompt(s, ticker, research.resolve_account(s, account)))

    @server.prompt(name="review_my_holdings", title="Review my holdings",
                   description="Check whether the case for each holding still holds and what "
                               "could go wrong, then save notes.")
    def review_my_holdings(account: Account = None) -> str:
        return _prompt_text(state, lambda s: research.prompt_review(s, research.resolve_account(s, account)))


def build_mcp(state, mode: str) -> MCPServer:
    """The server for `mode` ("read" or "write"); `state` is the FastAPI app state.

    Read tools are always registered. Write tools only in "write" mode."""
    if mode not in ("read", "write"):
        raise ValueError(f"MCP mode must be read or write, not {mode!r}")
    server = MCPServer("invstr", instructions=INSTRUCTIONS)
    register_read_tools(server, state)
    register_prompts(server, state)
    if mode == "write":
        register_write_tools(server, state)
    return server
