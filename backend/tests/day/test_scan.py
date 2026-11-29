"""The morning scan and what each day account watches (spec 3.3)."""

from datetime import date, timedelta

from sqlalchemy import select

from invstr.account_stocks import scan_symbols
from invstr.accounts import create_account, set_account_strategies, update_account
from invstr.data.types import SourceUnavailable
from invstr.day.data import MinuteBar, ScanHit, store_minutes
from invstr.day.orders import place_bracket
from invstr.day.scan import needed_markets, run_scan, watch_list
from invstr.models import AccountStrategy, DayEvent, DayScan, Symbol, Watchlist, WatchlistItem
from invstr.strategies import create_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.day.test_orders import MON, bought, bracket, day_account, symbol, utc

FRI = date(2026, 11, 20)


class FakeIntraday:
    """An intraday source: bars per (ticker, day), scan hits per market. `fail` makes every
    call raise; `until` (naive UTC) hides bars that haven't completed by then."""

    def __init__(self, name="ibkr", bars=None, hits=None, down_hits=None):
        self.name = name
        self.down_hits = down_hits or {}
        self.bars = bars or {}
        self.hits = hits or {}
        self.fail = False
        self.until = None
        self.fetches: list[tuple[str, date]] = []
        self.scans: list[str] = []
        self.down_scans: list[str] = []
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

    def scan(self, market, limit, side="UP"):
        (self.scans if side == "UP" else self.down_scans).append(market)
        if self.fail:
            raise SourceUnavailable(f"{self.name}: down")
        hits = self.hits if side == "UP" else self.down_hits
        if market not in hits:
            raise SourceUnavailable(f"{self.name}: no scanner for {market}")
        return hits[market][:limit]

    def max_history_days(self, bar_minutes):
        return 7


def minutes(day: date, start: str, n: int, price=100.0, volume=1000) -> list[MinuteBar]:
    """`n` one-minute bars from Toronto `start` on `day` (EST)."""
    t0 = utc(start, day)
    return [MinuteBar(t0 + timedelta(minutes=i), price, price + 0.1, price - 0.1, price, volume)
            for i in range(n)]


def hit(ticker, currency="USD", exchange="NASDAQ", gap=3.0, rel=2.0, reason="IBKR top % gainer"):
    return ScanHit(ticker, currency, exchange, gap, rel, reason)


def scan_strategy(s, name="Scan", markets=("US",)):
    defn = {"markets": list(markets),
            "buy_all": [{"left": {"kind": "indicator", "indicator": "close"}, "op": "above",
                         "right": {"kind": "number", "value": 1e9}}],
            "stop": {"kind": "PCT", "pct": 1}}
    return create_strategy(s, name=name, definition=defn, kind="DAY")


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
    update_account(s, acc.id, scan_top_n=3)  # a new day account scans US
    st = scan_strategy(s)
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

    assert src.scans == ["US"]  # CA isn't needed by any account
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
    assert scan_symbols(s, acc, MON) == {known["CCC"].id, known["BBB"].id, ddd.id}


def test_scan_only_the_markets_asked(s):
    acc = day_account(s)
    update_account(s, acc.id, scan_markets=["US", "CA"])
    st = scan_strategy(s, markets=("US", "CA"))
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(hits={"US": [hit("AAA")], "CA": [hit("RY", "CAD", "TSE")]})
    rows = run_scan(s, [src], day=MON, at=AT, markets=["CA"])
    assert src.scans == ["CA"] and [r.market for r in rows] == ["CA"]


def test_scan_without_history_keeps_scanner_order(s):
    acc = day_account(s)
    update_account(s, acc.id, scan_markets=["US", "CA"], scan_top_n=1)
    st = scan_strategy(s, markets=("US", "CA"))
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(name="yahoo", hits={
        "US": [hit("AAA"), hit("BBB")],
        "CA": [hit("RY", "CAD", "TSE"), hit("TD", "CAD", "TSE")]})
    rows = run_scan(s, [src], day=MON, at=AT)
    ranks = {(r.market, s.get(Symbol, r.symbol_id).ticker): r.rank for r in rows}
    assert ranks == {("US", "AAA"): 1, ("US", "BBB"): 2, ("CA", "RY"): 1, ("CA", "TD"): 2}
    tickers = {s.get(Symbol, i).ticker for i in scan_symbols(s, acc, MON)}
    assert tickers == {"AAA", "RY"}  # the account's top 1 of each market it scans
    [e] = s.scalars(select(DayEvent).where(DayEvent.kind == "SCAN")).all()
    assert e.text == "Morning scan: 2 stocks in play (US 1, TSX 1), from Yahoo"


def test_scan_falls_back_to_the_next_source(s):
    acc = day_account(s)
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    ibkr = FakeIntraday(name="ibkr")
    ibkr.fail = True
    yahoo = FakeIntraday(name="yahoo", hits={"US": [hit("AAA")]})
    rows = run_scan(s, [ibkr, yahoo], day=MON, at=AT)
    assert [r.source for r in rows] == ["yahoo"]


def test_scan_unavailable_logs_data_and_accounts_use_watchlists(s):
    acc = day_account(s)
    shop = symbol(s, "SHOP", "USD")
    wl = watchlist(s, "Mine", [shop])
    update_account(s, acc.id, watchlists_all=False, watchlist_ids=[wl.id])
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday()
    src.fail = True
    assert run_scan(s, [src], day=MON, at=AT) == []
    kinds = [(e.kind, e.text) for e in s.scalars(select(DayEvent))]
    assert kinds == [("DATA", ("Morning scan for US stocks unavailable (ibkr: down); "
                              "accounts use their watchlists only"))]
    assert watch_list(s, acc.id, MON) == [shop.id]


def test_no_scan_when_no_account_uses_it_or_market_closed(s):
    acc = day_account(s)
    update_account(s, acc.id, scan_on=False)
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(hits={"US": [hit("AAA")]})
    assert run_scan(s, [src], day=MON, at=AT) == []
    update_account(s, acc.id, scan_on=True)
    thanksgiving = date(2026, 11, 26)  # NYSE closed
    assert run_scan(s, [src], day=thanksgiving, at=utc("09:50", thanksgiving)) == []
    assert src.scans == []
    # an account without an active strategy doesn't need a scan either
    st.active = False
    s.flush()
    assert run_scan(s, [src], day=MON, at=AT) == []
    set_account_strategies(s, acc.id, [])
    assert run_scan(s, [src], day=MON, at=AT) == []
    assert src.scans == []


def test_needed_markets_include_an_investing_accounts_scan(s):
    rsi = create_strategy(s, name="RSI", definition=SEED_RSI_DEF)
    inv = create_account(s, "Invest")
    set_account_strategies(s, inv.id, [rsi.id])
    assert needed_markets(s, MON) == []  # its scan is off
    update_account(s, inv.id, scan_on=True, scan_markets=["CA"])
    assert needed_markets(s, MON) == ["CA"]  # no day account at all
    day = day_account(s)  # scans US, but has no strategy
    assert needed_markets(s, MON) == ["CA"]
    set_account_strategies(s, day.id, [scan_strategy(s).id])
    assert needed_markets(s, MON) == ["US", "CA"]
    rsi.active = False  # the investing account no longer uses its scan
    s.flush()
    assert needed_markets(s, MON) == ["US"]
    # a REPLAY account's scan never triggers the live scan
    rep = create_account(s, "Replay", kind="REPLAY")
    update_account(s, rep.id, scan_on=True, scan_markets=["CA"])
    s.add(AccountStrategy(account_id=rep.id, strategy_id=scan_strategy(s, "Other").id))
    s.flush()
    assert needed_markets(s, MON) == ["US"]


def test_watch_list_unions_scan_watchlists_positions_and_pending_orders(s):
    acc = day_account(s)
    other = day_account(s, name="Other")
    us1, us2, us3 = symbol(s, "AAA", "USD"), symbol(s, "BBB", "USD"), symbol(s, "CCC", "USD")
    ry, td, shop = symbol(s, "RY"), symbol(s, "TD"), symbol(s, "SHOP")
    msft = symbol(s, "MSFT", "USD")
    cad_list = watchlist(s, "Banks", [ry, msft])
    watchlist(s, "Not ticked", [symbol(s, "ENB")])
    update_account(s, acc.id, watchlists_all=False, watchlist_ids=[cad_list.id], scan_top_n=2)
    scanner = scan_strategy(s)
    banks = scan_strategy(s, name="Banks", markets=("CA",))
    set_account_strategies(s, acc.id, [scanner.id, banks.id])
    for rank, sym in enumerate((us1, us2, us3), start=1):
        s.add(DayScan(date=MON, market="US", symbol_id=sym.id, rank=rank, source="ibkr"))
    s.add(DayScan(date=date(2026, 11, 20), market="US", symbol_id=us3.id, rank=1,
                  source="ibkr"))  # another day's scan
    s.flush()
    bought(s, acc, td)  # an OPEN position
    place_bracket(s, acc.id, bracket(shop), at=utc("10:30"))  # a PENDING order
    assert watch_list(s, acc.id, MON) == sorted([us1.id, us2.id, ry.id, msft.id, td.id,
                                                 shop.id])
    assert watch_list(s, other.id, MON) == []  # no strategies: no markets
    banks.active = False  # US only: the CA stock on the list drops
    s.flush()
    assert watch_list(s, acc.id, MON) == sorted([us1.id, us2.id, msft.id, td.id, shop.id])
    banks.active, scanner.active = True, False  # CA only: US picks and MSFT drop
    s.flush()
    assert watch_list(s, acc.id, MON) == sorted([ry.id, td.id, shop.id])


def test_scan_fills_empty_names_from_hits_without_overwriting(s):
    acc = day_account(s)
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    known = symbol(s, "OLD", "USD")
    known.name = "Kept Name"
    blank = symbol(s, "BLK", "USD")
    blank.name = ""
    named = lambda t, n: ScanHit(t, "USD", "NASDAQ", 1.0, 2.0, "r", n)
    src = FakeIntraday(hits={"US": [named("NEW", "New Co"), named("OLD", "Other"),
                                    named("BLK", "Blank Co"), hit("NONAME")]})
    run_scan(s, [src], day=MON, at=AT)
    names = {x.ticker: x.name for x in s.scalars(select(Symbol)) if x.ticker in
             ("NEW", "OLD", "BLK", "NONAME")}
    assert names == {"NEW": "New Co", "OLD": "Kept Name", "BLK": "Blank Co", "NONAME": ""}


def test_scan_stores_losers(s):
    acc = day_account(s)
    st = scan_strategy(s)
    set_account_strategies(s, acc.id, [st.id])
    src = FakeIntraday(hits={"US": [hit("AAA")]},
                       down_hits={"US": [hit("ZZZ", reason="IBKR top % loser")]})
    run_scan(s, [src], day=MON, at=AT)
    got = {(s.get(Symbol, r.symbol_id).ticker, r.side, r.rank) for r in s.scalars(select(DayScan))}
    assert got == {("AAA", "UP", 1), ("ZZZ", "DOWN", 1)}
    [e] = s.scalars(select(DayEvent).where(DayEvent.kind == "SCAN")).all()
    assert e.text == "Morning scan: 2 stocks in play (US 1 up, 1 down), from IBKR"


def test_failed_losers_scan_logs_data_and_keeps_up_rows(s):
    acc = day_account(s)
    set_account_strategies(s, acc.id, [scan_strategy(s).id])
    run_scan(s, [FakeIntraday(hits={"US": [hit("AAA")]}, down_hits={"US": [hit("ZZZ")]})],
             day=MON, at=AT)
    run_scan(s, [FakeIntraday(hits={"US": [hit("AAA")]})], day=MON, at=AT)  # no losers scanner
    got = {(s.get(Symbol, r.symbol_id).ticker, r.side) for r in s.scalars(select(DayScan))}
    assert got == {("AAA", "UP"), ("ZZZ", "DOWN")}  # the failed side keeps what it had
    [e] = s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")).all()
    assert "US losers unavailable" in e.text


def test_short_strategy_uses_losers(s):
    from invstr.account_stocks import stocks_for
    acc = day_account(s)
    set_account_strategies(s, acc.id, [scan_strategy(s).id])
    run_scan(s, [FakeIntraday(hits={"US": [hit("AAA")]}, down_hits={"US": [hit("ZZZ")]})],
             day=MON, at=AT)
    names = lambda ids: {s.get(Symbol, i).ticker for i in ids}
    assert names(stocks_for(s, acc, MON, "SHORT")) == {"ZZZ"}
    assert names(stocks_for(s, acc, MON, "LONG")) == {"AAA"}


def test_losers_not_scanned_after_a_gainers_failure(s):
    acc = day_account(s)
    set_account_strategies(s, acc.id, [scan_strategy(s).id])
    src = FakeIntraday(down_hits={"US": [hit("ZZZ")]})  # no gainers scanner
    assert run_scan(s, [src], day=MON, at=AT) == []
    assert src.scans == ["US"] and src.down_scans == []
    [e] = s.scalars(select(DayEvent).where(DayEvent.kind == "DATA")).all()
    assert "stocks unavailable" in e.text
