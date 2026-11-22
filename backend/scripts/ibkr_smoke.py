"""Manual smoke check for price sources. Read-only; places no orders.

  uv run python scripts/ibkr_smoke.py --host 127.0.0.1 --port 4001
  uv run python scripts/ibkr_smoke.py --yahoo
"""

import argparse
from datetime import date, timedelta

from invstr.data.ibkr import IbkrSource
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.data.yahoo import YahooSource


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=4001)
    p.add_argument("--client-id", type=int, default=91)
    p.add_argument("--yahoo", action="store_true", help="use Yahoo instead of IBKR")
    a = p.parse_args()
    src = YahooSource() if a.yahoo else IbkrSource(a.host, a.port, a.client_id)
    end = date.today()
    start = end - timedelta(days=14)
    print(f"source: {src.name}")
    try:
        for ref in (SymbolRef("AAPL", "USD", "NASDAQ"), SymbolRef("SHOP", "CAD", "TSE")):
            bars = src.fetch_bars(ref, start, end)
            print(f"{ref.ticker} ({ref.currency}): {len(bars)} bars, last 5:")
            for b in bars[-5:]:
                print(f"  {b.date} o={b.open} h={b.high} l={b.low} c={b.close} adj={b.adj_close} v={b.volume}")
        fx = src.fetch_usd_cad(end - timedelta(days=7), end)
        last = max(fx) if fx else None
        print(f"USD/CAD: {fx[last] if last else 'none'} on {last}")
        if isinstance(src, IbkrSource):
            print("search_symbols('shop'):")
            for r in src.search_symbols("shop"):
                print(f"  {r}")
    except SourceUnavailable as e:
        print(f"UNAVAILABLE: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
