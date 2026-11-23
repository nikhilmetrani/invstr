"""Gateway check for intraday data: `python -m invstr.day.check`. Read-only; exits 0."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from invstr.config import Config
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.data import TORONTO, MinuteBar

SAMPLES = (SymbolRef("AAPL", "USD", "NASDAQ"), SymbolRef("RY", "CAD", "TSE"))


def last_weekday(today: date) -> date:
    d = today
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def check_bars(src, ref: SymbolRef, today: date) -> str:
    """One line: whether `src` served 1-minute bars for `ref` today or the last session."""
    day = last_weekday(today)
    for _ in range(4):  # step back over a holiday
        try:
            bars: list[MinuteBar] = src.fetch_minutes(ref, day, 1)
        except SourceUnavailable as e:
            return f"{ref.ticker}: FAILED ({e})"
        if bars:
            mdt = getattr(src, "last_market_data_type", None)
            kind = {3: "delayed", 1: "live"}.get(mdt, "")
            kind = f", {kind}" if kind else ""
            return f"{ref.ticker}: OK, {len(bars)} bars on {day}{kind}"
        day = last_weekday(day - timedelta(days=1))
    return f"{ref.ticker}: no bars in the last few sessions (no market data subscription?)"


def check_scan(src, market: str) -> str:
    try:
        hits = src.scan(market, 20)
    except SourceUnavailable as e:
        return f"scan {market}: FAILED ({e})"
    if not hits:
        return f"scan {market}: no rows (market closed, or no scanner access)"
    return f"scan {market}: OK, {len(hits)} rows, first {', '.join(h.ticker for h in hits[:3])}"


def format_report(src, today: date) -> str:
    lines = [f"Intraday check against source '{src.name}'"]
    lines += [check_bars(src, ref, today) for ref in SAMPLES]
    lines += [check_scan(src, m) for m in ("US", "CA")]
    return "\n".join(lines)


def main() -> int:
    from invstr.day.ibkr_intraday import IbkrIntraday

    cfg = Config()
    src = IbkrIntraday(cfg.ib_host, cfg.ib_port, cfg.ib_client_id + 4)
    print(format_report(src, datetime.now(TORONTO).date()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
