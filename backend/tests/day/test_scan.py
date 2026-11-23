"""The morning scan and what each day account watches (spec 3.3)."""

from datetime import date, timedelta

from sqlalchemy import select

from invstr.accounts import set_account_strategies
from invstr.data.types import SourceUnavailable
from invstr.day.data import MinuteBar, ScanHit, store_minutes
from invstr.day.orders import place_bracket
from invstr.day.scan import run_scan, scan_picks, watch_list
from invstr.models import DayEvent, DayScan, Symbol, Watchlist, WatchlistItem
from invstr.strategies import create_strategy
from tests.day.test_orders import MON, bought, bracket, day_account, symbol, utc

FRI = date(2026, 11, 20)


class FakeIntraday:
    """An intraday source: bars per (ticker, day), scan hits per market. `fail` makes every
    call raise; `until` (naive UTC) hides bars that haven't completed by then."""

    def __init__(self, name="ibkr", bars=None, hits=None):
        self.name = name
        self.bars = bars or {}
        self.hits = hits or {}
        self.fail = False
        self.until = None
        self.fetches: list[tuple[str, date]] = []
        self.scans: list[str] = []
        self.on_fetch = None

    def fetch_minutes(self, ref, day, bar_minutes=1):
        self.fetches.append((ref.ticker, day))
        if self.on_fetch:
            self.on_fetch()
        if self.fail:
            raise SourceUnavailable(f"{self.name}: down")
        out = self.bars.get((ref.ticker, day), [])
        if self.until is not None:
            out = [b for b in out if b.ts + timedelta(minutes=1) <= self.until]
        return list(out)

    def scan(self, market, limit):
        self.scans.append(market)
        if self.fail:
            raise SourceUnavailable(f"{self.name}: down")
        if market not in self.hits:
            raise SourceUnavailable(f"{self.name}: no scanner for {market}")
        return self.hits[market][:limit]

    def max_history_days(self, bar_minutes):
        return 7


def minutes(day: date, start: str, n: int, price=100.0, volume=1000) -> list[MinuteBar]:
    """`n` one-minute bars from Toronto `start` on `day` (EST)."""
    t0 = utc(start, day)
    return [MinuteBar(t0 + timedelta(minutes=i), price, price + 0.1, price - 0.1, price, volume)
            for i in range(n)]


def hit(ticker, currency="USD", exchange="NASDAQ", gap=3.0, rel=2.0, reason="IBKR top % gainer"):
    return ScanHit(ticker, currency, exchange, gap, rel, reason)


def scan_strategy(s, name="Scan", markets=("US",), top_n=2, use_scan=True, watchlist_ids=()):
    defn = {"markets": list(markets), "use_scan": use_scan, "top_n": top_n,
            "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                         "right": {"kind": "number", "value": 1e9}}],
            "stop": {"kind": "PCT", "pct": 1}}
    return create_strategy(s, name=name, definition=defn, watchlist_ids=list(watchlist_ids),
                           kind="DAY")


def watchlist(s, name, syms):
    wl = Watchlist(name=name)
    s.add(wl)
    s.flush()
    for sym in syms:
        s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    s.flush()
    return wl


AT = utc("09:50")


def test_scan_creates_symbols_and_ranks_by_relative_volume(s):
    acc = day_account(s)
    st = scan_strategy(s, top_n=3)
    set_account_strategies(s, acc.id, [st.id])
    # Known stocks with stored bars: opening-range volume vs Friday's: AAA 1x, BBB 2x, CCC 4x.
    # DDD is new: the scanner's 1.5 stands in; EEE has neither and comes last.
    known = {}
    for t, today_vol in (("AAA", 1000), ("BBB", 2000), ("CCC", 4000)):
        known[t] = symbol(s, t, "USD")
        store_minutes(s, known[t].id, minutes(MON, "09:30", 6, volume=today_vol), "ibkr")
        store_minutes(s, known[t].id, minutes(FRI, "09:30", 390, volume=1000), "ibkr")
    src = FakeIntraday(hits={"US": [hit("EEE", rel=None), hit("AAA", rel=9.0),
                                    hit("BBB", gap=None, rel=None), hit("CCC"),
                                    hit("DDD", exchange="NYSE", rel=1.5)]})
    rows = run_scan(s, [src], day=MON, at=AT)

    assert src.scans == ["US"]  # CA isn't needed by any strategy
    assert src.fetches == []  # the scan fetches no bars
    ddd = s.scalar(select(Symbol).where(Symbol.ticker == "DDD"))
    assert (ddd.currency, ddd.exchange) == ("USD", "NYSE")
    by_ticker = {s.get(Symbol, r.symbol_id).ticker: r for r in rows}
    assert [s.get(Symbol, r.symbol_id).ticker for r in sorted(rows, key=lambda r: r.rank)] == \
        ["CCC", "BBB", "DDD", "AAA", "EEE"]
    assert by_ticker["CCC"].rel_volume == 4.0 and by_ticker["AAA"].rel_volume == 1.0
    assert by_ticker["DDD"].rel_volume == 1.5 and by_ticker["EEE"].rel_volume is None
    assert by_ticker["AAA"].symbol_id == known["AAA"].id
    assert by_ticker["AAA"].gap_pct == 3.0 and by_ticker["BBB"].gap_pct is None
    assert {r.source for r in rows} == {"ibkr"} and {r.market for r in rows} == {"US"}
    assert by_ticker["AAA"].reason == "IBKR top % gainer"
    assert len(s.scalars(select(DayScan)).all()) == 5
    events = s.scalars(select(DayEvent).where(DayEvent.kind == "SCAN")).all()
    assert [e.text for e in events] == ["Morning scan: 3 stocks in play (US 3), from IBKR"]
    assert scan_picks(s, MON) == {st.id: [known["CCC"].id, known["BBB"].id, ddd.id]}


def test_scan_only_the_markets_asked(s):
    acc = day_account(s)
    st = scan_strategy(s, markets=("US", "CA"))
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(hits={"US": [hit("AAA")], "CA": [hit("RY", "CAD", "TSE")]})
    rows = run_scan(s, [src], day=MON, at=AT, markets=["CA"])
    assert src.scans == ["CA"] and [r.market for r in rows] == ["CA"]


def test_scan_without_history_keeps_scanner_order(s):
    acc = day_account(s)
    st = scan_strategy(s, markets=("US", "CA"), top_n=3)
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(name="yahoo", hits={
        "US": [hit("AAA"), hit("BBB")],
        "CA": [hit("RY", "CAD", "TSE"), hit("TD", "CAD", "TSE")]})
    rows = run_scan(s, [src], day=MON, at=AT)
    ranks = {(r.market, s.get(Symbol, r.symbol_id).ticker): r.rank for r in rows}
    assert ranks == {("US", "AAA"): 1, ("US", "BBB"): 2, ("CA", "RY"): 1, ("CA", "TD"): 2}
    tickers = [s.get(Symbol, i).ticker for i in scan_picks(s, MON)[st.id]]
    assert tickers == ["AAA", "RY", "BBB"]  # by rank across the strategy's markets
    [e] = s.scalars(select(DayEvent).where(DayEvent.kind == "SCAN")).all()
    assert e.text == "Morning scan: 3 stocks in play (US 2, TSX 1), from Yahoo"


def test_scan_falls_back_to_the_next_source(s):
    acc = day_account(s)
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    ibkr = FakeIntraday(name="ibkr")
    ibkr.fail = True
    yahoo = FakeIntraday(name="yahoo", hits={"US": [hit("AAA")]})
    rows = run_scan(s, [ibkr, yahoo], day=MON, at=AT)
    assert [r.source for r in rows] == ["yahoo"]


def test_scan_unavailable_logs_data_and_strategies_use_watchlists(s):
    acc = day_account(s)
    shop = symbol(s, "SHOP", "USD")
    wl = watchlist(s, "Mine", [shop])
    st = scan_strategy(s, watchlist_ids=[wl.id])
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday()
    src.fail = True
    assert run_scan(s, [src], day=MON, at=AT) == []
    kinds = [(e.kind, e.text) for e in s.scalars(select(DayEvent))]
    assert kinds == [("DATA", ("Morning scan for US stocks unavailable (ibkr: down); "
                              "strategies use their watchlists only"))]
    assert watch_list(s, acc.id, MON) == [shop.id]


def test_no_scan_when_no_strategy_uses_it_or_market_closed(s):
    acc = day_account(s)
    st = scan_strategy(s, use_scan=False)
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(hits={"US": [hit("AAA")]})
    assert run_scan(s, [src], day=MON, at=AT) == []
    st2 = scan_strategy(s, name="US scan")
    set_account_strategies(s, acc.id, [st.id, st2.id])
    thanksgiving = date(2026, 11, 26)  # NYSE closed
    assert run_scan(s, [src], day=thanksgiving, at=utc("09:50", thanksgiving)) == []
    assert src.scans == []
    # an unassigned or paused strategy doesn't need a scan either
    set_account_strategies(s, acc.id, [])
    assert run_scan(s, [src], day=MON, at=AT) == []
    assert src.scans == []


def test_watch_list_unions_scan_watchlists_positions_and_pending_orders(s):
    acc = day_account(s)
    other = day_account(s, name="Other")
    us1, us2, us3 = symbol(s, "AAA", "USD"), symbol(s, "BBB", "USD"), symbol(s, "CCC", "USD")
    ry, td, shop = symbol(s, "RY"), symbol(s, "TD"), symbol(s, "SHOP")
    cad_list = watchlist(s, "Banks", [ry, us3])  # us3 is outside a CA strategy's markets
    scanner = scan_strategy(s, top_n=2)
    banks = scan_strategy(s, name="Banks", markets=("CA",), use_scan=False,
                          watchlist_ids=[cad_list.id])
    set_account_strategies(s, acc.id, [scanner.id, banks.id])
    for rank, sym in enumerate((us1, us2, us3), start=1):
        s.add(DayScan(date=MON, market="US", symbol_id=sym.id, rank=rank, source="ibkr"))
    s.add(DayScan(date=date(2026, 11, 20), market="US", symbol_id=us3.id, rank=1,
                  source="ibkr"))  # another day's scan
    s.flush()
    bought(s, acc, td)  # an OPEN position
    place_bracket(s, acc.id, bracket(shop), at=utc("10:30"))  # a PENDING order
    assert watch_list(s, acc.id, MON) == sorted([us1.id, us2.id, ry.id, td.id, shop.id])
    assert watch_list(s, other.id, MON) == []
    banks.active = False
    s.flush()
    assert watch_list(s, acc.id, MON) == sorted([us1.id, us2.id, td.id, shop.id])
