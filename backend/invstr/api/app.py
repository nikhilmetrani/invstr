"""FastAPI app factory. Nothing here runs at import time; launch with
`uvicorn --factory invstr.api.app:default_app`."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from mcp.server.transport_security import TransportSecuritySettings

from invstr.api import (
    routes_account,
    routes_accounts,
    routes_dashboard,
    routes_day,
    routes_import,
    routes_notifications,
    routes_orders,
    routes_overview,
    routes_plans,
    routes_quotes,
    routes_replays,
    routes_research,
    routes_runs,
    routes_scans,
    routes_settings,
    routes_stocks,
    routes_strategies,
    routes_watchlists,
)
from invstr.app_settings import get_app_settings
from invstr.config import Config
from invstr.data.ibkr import IbkrPortfolio, IbkrSource
from invstr.data.types import BarSource, SymbolRef
from invstr.data.yahoo import YahooSource
from invstr.data.yahoo import search_symbols as yahoo_search_symbols
from invstr.day.data import intraday_sources, replay_daily_sources, replay_sources
from invstr.day.live import DayLive
from invstr.db import init_db, make_engine, make_session_factory
from invstr.gateway import GatewayMonitor
from invstr.mcp.server import build_mcp
from invstr.paper.replay import start_result_backfill
from invstr.replays.common import fail_interrupted
from invstr.scheduler import start_scheduler
from invstr.seed import seed, starting_deposit_date

log = logging.getLogger(__name__)


def _build_sources(config: Config) -> list[BarSource]:
    out: list[BarSource] = []
    for name in config.data_sources:
        if name == "ibkr":
            out.append(IbkrSource(config.ib_host, config.ib_port, config.ib_client_id))
        elif name == "yahoo":
            out.append(YahooSource())
        else:
            raise ValueError(f"unknown data source: {name!r}")
    return out


def create_app(
    config: Config,
    *,
    sources: list[BarSource] | None = None,
    start_jobs: bool = True,
    clock: Callable[[], datetime] | None = None,
    symbol_search: Callable[[str], list[SymbolRef]] | None = None,
    gateway_ping: Callable[[], bool] | None = None,
    portfolio_reader: Callable[[str | None], IbkrPortfolio] | None = None,
) -> FastAPI:
    tz = ZoneInfo(config.tz)
    clock = clock or (lambda: datetime.now(tz))
    engine = make_engine(config.db_path)
    init_db(engine)
    session_factory = make_session_factory(engine)
    with session_factory() as s:
        seed(s, starting_deposit_date(clock(), tz))
        fail_interrupted(s)  # no replay thread survives a restart
        s.commit()
        weekday = get_app_settings(s).relogin_weekday

    # IB Gateway rejects a second connection on a client id already in use, so the runs'
    # data source (ib_client_id), the gateway ping (+1), symbol search (+2), import (+3),
    # intraday feed and scan (+4) and replay history (+5) differ.
    # Without "ibkr" in DATA_SOURCES (local development) the app never contacts IB Gateway:
    # no gateway checks, and symbol search goes to Yahoo.
    ibkr_enabled = "ibkr" in config.data_sources
    monitor: GatewayMonitor | None = None
    if ibkr_enabled or gateway_ping is not None:
        ping = gateway_ping or IbkrSource(
            config.ib_host, config.ib_port, config.ib_client_id + 1).ping
        monitor = GatewayMonitor(ping, weekday, clock)
    if symbol_search is None:
        symbol_search = (
            IbkrSource(config.ib_host, config.ib_port, config.ib_client_id + 2).search_symbols
            if ibkr_enabled else yahoo_search_symbols)
    if portfolio_reader is None and ibkr_enabled:
        portfolio_reader = IbkrSource(
            config.ib_host, config.ib_port, config.ib_client_id + 3).read_portfolio
    sources = _build_sources(config) if sources is None else sources

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = None
        if start_jobs:
            scheduler = start_scheduler(config, session_factory, sources, monitor, clock=clock,
                                        day_live=app.state.day_live.tick)
            # replays finished before their results were stored: store them once, off the
            # start-up path
            app.state.result_backfill = start_result_backfill(session_factory)
        try:
            async with AsyncExitStack() as stack:
                if config.mcp != "off":
                    await stack.enter_async_context(mcp_server.session_manager.run())
                yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)
            engine.dispose()

    mcp_server = None  # built once the app (and its state) exists
    app = FastAPI(title="invstr", lifespan=lifespan)
    app.state.config = config
    app.state.session_factory = session_factory
    app.state.sources = sources
    app.state.intraday_sources = intraday_sources(config)
    app.state.replay_sources = replay_sources(config)
    app.state.replay_daily_sources = replay_daily_sources(config)
    app.state.day_live = DayLive(session_factory, app.state.intraday_sources, clock=clock)
    app.state.clock = clock
    app.state.monitor = monitor
    app.state.symbol_search = symbol_search
    app.state.ibkr_enabled = ibkr_enabled
    app.state.portfolio_reader = portfolio_reader
    app.state.run_thread = None
    app.state.backfill_thread = None

    for module in (routes_dashboard, routes_accounts, routes_import, routes_account, routes_orders,
                   routes_watchlists, routes_settings, routes_runs, routes_strategies,
                   routes_plans, routes_day, routes_replays, routes_notifications,
                   routes_scans, routes_research, routes_quotes,
                   routes_overview, routes_stocks):
        app.include_router(module.router)

    if config.mcp != "off":
        mcp_server = build_mcp(app.state, config.mcp)
        _mount_mcp(app, mcp_server)

    if config.static_dir:
        _mount_spa(app, Path(config.static_dir).resolve())
    return app


def _mount_mcp(app: FastAPI, server) -> None:
    """Serve the MCP server at exactly /mcp (stateless streamable HTTP). Its routes are added
    to the app itself, not mounted under a prefix, so /mcp needs no redirect; this runs before
    the SPA catch-all. The session manager is started in the app's lifespan.

    DNS-rebinding protection is off: it only accepts a localhost Host header, and Claude
    Desktop reaches the NAS by its address. invstr is reachable from the home network only."""
    mcp_app = server.streamable_http_app(
        stateless_http=True, transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False))
    app.router.routes.extend(mcp_app.routes)
    app.add_middleware(_RefuseBrowserOrigin)


class _RefuseBrowserOrigin:
    """403 for any /mcp request carrying an Origin header. Browsers send Origin (on every
    POST); the stdio bridge Claude Desktop uses does not. So a web page open on the home
    network cannot drive the tools, write tools included. Pure ASGI: it leaves the MCP
    server's streamed responses alone."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if (scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp"
                and any(k == b"origin" for k, _ in scope["headers"])):
            await PlainTextResponse("requests from a browser are not accepted",
                                    status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _mount_spa(app: FastAPI, root: Path) -> None:
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith(("api/", ".well-known/")):
            raise HTTPException(404, "Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)


def default_app() -> FastAPI:
    return create_app(Config())
