from invstr.data.types import SymbolRef
from invstr.data.yahoo import yahoo_symbol


def test_yahoo_symbol():
    assert yahoo_symbol(SymbolRef("RCI.B", "CAD", "TSE")) == "RCI-B.TO"
    assert yahoo_symbol(SymbolRef("BRK.B", "USD", "NYSE")) == "BRK-B"
    assert yahoo_symbol(SymbolRef("SHOP", "CAD", "TSE")) == "SHOP.TO"
    assert yahoo_symbol(SymbolRef("AAPL", "USD", "NASDAQ")) == "AAPL"


def test_yahoo_symbol_maps_spaces():  # M10: IBKR returns "BRK B"
    assert yahoo_symbol(SymbolRef("BRK B", "USD", "NYSE")) == "BRK-B"
    assert yahoo_symbol(SymbolRef("RCI B", "CAD", "TSE")) == "RCI-B.TO"


def test_yahoo_symbol_venture_suffix():  # M10
    assert yahoo_symbol(SymbolRef("ABC", "CAD", "VENTURE")) == "ABC.V"
    assert yahoo_symbol(SymbolRef("ABC", "CAD", "")) == "ABC.TO"
    assert yahoo_symbol(SymbolRef("ABC", "USD", "VENTURE")) == "ABC"


def test_search_quotes_map_to_symbol_refs():
    from invstr.data.yahoo import refs_from_quotes

    quotes = [
        {"symbol": "SHOP", "exchange": "NMS", "quoteType": "EQUITY"},
        {"symbol": "SHOP.TO", "exchange": "TOR", "quoteType": "EQUITY"},
        {"symbol": "SHPE.TO", "exchange": "TOR", "quoteType": "ETF"},
        {"symbol": "307.DE", "exchange": "GER", "quoteType": "EQUITY"},  # not US/TSX
        {"symbol": "SHOP260116C00100000", "exchange": "OPR", "quoteType": "OPTION"},
        {"symbol": "BRK-B", "exchange": "NYQ", "quoteType": "EQUITY"},
        {"symbol": "RCI-B.TO", "exchange": "TOR", "quoteType": "EQUITY"},
        {"symbol": "ABC.V", "exchange": "VAN", "quoteType": "EQUITY"},
        {"exchange": "NMS", "quoteType": "EQUITY"},  # malformed: no symbol
    ]
    assert refs_from_quotes(quotes) == [
        SymbolRef("SHOP", "USD", "NASDAQ"),
        SymbolRef("SHOP", "CAD", "TSE"),
        SymbolRef("SHPE", "CAD", "TSE"),
        SymbolRef("BRK B", "USD", "NYSE"),
        SymbolRef("RCI.B", "CAD", "TSE"),
        SymbolRef("ABC", "CAD", "VENTURE"),
    ]


def test_search_refs_round_trip_to_yahoo_tickers():
    from invstr.data.yahoo import refs_from_quotes

    for sym, ex in [("BRK-B", "NYQ"), ("RCI-B.TO", "TOR"), ("ABC.V", "VAN"), ("AAPL", "NMS")]:
        (ref,) = refs_from_quotes([{"symbol": sym, "exchange": ex, "quoteType": "EQUITY"}])
        assert yahoo_symbol(ref) == sym
