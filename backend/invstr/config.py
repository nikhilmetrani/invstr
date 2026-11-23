from typing import Literal

from pydantic_settings import BaseSettings


class Config(BaseSettings):
    db_path: str = "/data/invstr.db"
    ib_host: str = "ib-gateway"
    ib_port: int = 4003
    ib_client_id: int = 17
    data_sources: list[str] = ["ibkr", "yahoo"]
    static_dir: str | None = None
    tz: str = "America/Toronto"
    # Claude Desktop connection (MCP server at /mcp): off | read (read tools only) | write
    mcp: Literal["off", "read", "write"] = "off"
