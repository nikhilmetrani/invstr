"""An app with seeded data and a read-only MCP server over it, driven by the SDK's in-memory client."""

import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from invstr.api.app import create_app
from invstr.calendar import TORONTO
from invstr.config import Config
from invstr.mcp.server import build_mcp
from invstr.models import (
    AccountSnapshot,
    FxRate,
    HoldingPlan,
    Order,
    Signal,
    SignalAction,
    Strategy,
    Trade,
)
from tests.fakes import make_bars
from tests.paper.helpers import FRI, MON, hold, load_bars, symbol

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=TORONTO)  # Monday


def make_app(tmp_path, **cfg):
    config = Config(db_path=str(tmp_path / "mcp.db"), data_sources=["yahoo"], **cfg)
    return create_app(config, sources=[], start_jobs=False, clock=lambda: NOW)


def call(server, name, /, **args):
    """Call a tool through the SDK's in-memory client; returns (is_error, parsed JSON or text)."""
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            return await c.call_tool(name, args)

    res = asyncio.run(go())
    text = res.content[0].text
    return res.is_error, (text if res.is_error else json.loads(text))


def tool_names(server) -> set[str]:
    from mcp.client import Client

    async def go():
        async with Client(server) as c:
            return {t.name for t in (await c.list_tools()).tools}

    return asyncio.run(go())


@pytest.fixture
def app(tmp_path):
    app = make_app(tmp_path)
    sf = app.state.session_factory
    with sf() as s:
        s.add(FxRate(date=FRI, usd_cad=Decimal("1.40"), source="fake"))
        acct_strategy = s.query(Strategy).first()
        aaa = symbol(s, "AAA")
        # 300 weekdays of bars ending Friday 2026-11-20 (a steady climb)
        start = FRI - timedelta(days=420)
        bars = make_bars(start, [20 + i * 0.1 for i in range(300)])
        shift = FRI - bars[-1].date
        bars = [type(b)(b.date + shift, *[getattr(b, f) for f in
                ("open", "high", "low", "close", "adj_close", "volume")]) for b in bars]
        load_bars(s, aaa, bars)
        pos = hold(s, aaa, 10, "40", strategy_id=acct_strategy.id)
        s.add(Trade(position_id=pos.id, side="BUY", shares=Decimal(10), price=Decimal(40),
                    currency="CAD", fill_date=FRI, reason="SIGNAL", avg_cost=Decimal(40)))
        s.add(HoldingPlan(account_id=1, symbol_id=aaa.id, max_value_cad=Decimal(1000)))
        s.add(Order(account_id=1, symbol_id=aaa.id, side="BUY", shares=Decimal(2),
                    fill_on=MON, status="PENDING"))
        s.add(AccountSnapshot(account_id=1, date=FRI, total_cad=Decimal(10100),
                              net_deposits_cad=Decimal(10000), usd_cad=Decimal("1.40")))
        sig = Signal(run_date=FRI, strategy_id=acct_strategy.id, symbol_id=aaa.id, side="BUY",
                     close=Decimal(50), indicator_value=25.0, rank_score=1.0, status="NEW")
        old = Signal(run_date=FRI - timedelta(days=30), strategy_id=acct_strategy.id,
                     symbol_id=aaa.id, side="BUY", close=Decimal(45), indicator_value=20.0,
                     rank_score=1.0, status="NEW")
        s.add_all([sig, old])
        s.flush()
        s.add(SignalAction(signal_id=sig.id, account_id=1, status="SKIPPED"))
        s.commit()
    return app


@pytest.fixture
def server(app):
    return build_mcp(app.state, "read")

