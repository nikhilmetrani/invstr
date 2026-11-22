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
